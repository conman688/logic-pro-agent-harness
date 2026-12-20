# Review: X1 adversarial review and alignment audit
Status: awaiting-response

## Request (Claude)

- Branch: `review/x1-adversarial` from [main at d67b973](https://github.com/conman688/Logic-Pro-Harness/tree/d67b973). Standalone audit requested in `CODEX-adversarial-review-prompt.md`. No open PR at intake.
- Diff: `git diff 4156d84..d67b973` plus a whole-harness audit. First-parent merges #27–32 are `4246e91`, `d672ca8`, `a46d961`, `6e22e28`, `07a2cea`, `d67b973`. Separate local preview of `auto/chord-feel` with song.py blob `17a535c7` and test_feel.py blob `ac4a0b56`. Neither preview file is in this commit.
- Tests: Python 3.14.7, 1,117 passed with the merged song module, 1,125 passed with the local preview. 35 deselected each. No library or live Logic tier. No crash count measured.
- Test song: Offline MIDI and synthetic signals only. No user projects opened or auditioned.

### What changed

#27 changed romantic sound selection and crash detection. #28 added ballads, voicing and diatonic rules. #29 added octave inference and scratch projects. #30 added patch-specific bends. #31 and #32 added part selection and instrument requests. The local preview moves note groups after composition.

### How to verify

From `logic-pro/agent-harness`, use isolated temporary HOME and CLI_ANYTHING_LOGIC_PRO_HOME, local PYTHONPATH and `python3 -m pytest -p no:cacheprovider cli_anything/logic_pro/tests --ignore=cli_anything/logic_pro/tests/test_full_e2e.py -m "not gui and not library and not smoke" -q`. For the merged comparison I loaded the committed song.py into the module in memory and excluded the untracked test_feel.py. Other tracked Python files matched main.

Paths below start at `logic-pro/agent-harness/cli_anything/logic_pro/` unless named otherwise. Lines reference d67b973 except the two preview findings. For brief examples use seed 1, full length, an empty temporary cache, the real YAML and the all-installed resolver from `tests/test_instrument_words.py:13–21` with default_kit returning None. “grid” forces offline drums. Synthetic audio is mono float, 44,100 Hz, 16-bit metadata. In examples `tone(f,d)` means `0.2*np.sin(2*np.pi*f*np.arange(int(44100*d))/44100)` and `A(x)` means `analysis.Audio(x,44100,1,16)`. Test lines specify regression assertions, including mock scenarios for live code. Only offline observations are claimed.

### What was measured in Logic (Codex cannot re-run these)

LOGIC.md:499–570 records the 808 response, CC11 releases, pad attacks and kit spectra. ROADMAP.md:735–850 records the ballad bass failure, instrument probes, 25 large slides, and a 69-stem octave comparison. LOGIC.md:571–753 records the hazards. These are earlier measurements. All new GUI, port, playback and mix consequences below are **unverified: needs Logic**.

### Where bugs are most likely

A command can discard unsaved work. A missing part can still get an “All parts verified” result. Patch choice, note generation and readback make different assumptions about what actually played. Treat these as release blockers.

### Known gaps (not findings unless they are worse than stated)

The previous reviews already note unprobed fallbacks and no upper-octave check. The roadmap already records repeated hooks, counter overlap and the lack of a vocal mix. Part 2 treats those as product gaps. Part 1 identifies incorrect outputs and unsafe paths.

## Findings (Codex)

### Part 1. Adversarial review

### C1. Default close discards unsaved changes and can target the wrong project
- Severity: high
- Where: core/project.py:66–83,125–133,349–354 and logic_pro_cli.py:201–208
- Evidence: With project A gone and modified B open, the session still points to A. The lookup falls back to the first document. The default is False and AppleScript gets `saving no` for B. Even with the right project, a plain close skips the dirty check used at lines 161–166. Probe cleanup uses this same path.
- Test: Fake list_documents with B only and spy on _close_document. Require zero closes for a stale path or a dirty default close. Require explicit discard intent bound to the exact document, including scratch cleanup.

### C2. Reusing an output folder destroys other work before the build succeeds
- Severity: high
- Where: core/song.py:1775–1784,1795,1827–1837,1948 and core/midi.py:402–409
- Evidence: A folder with old song.yaml, report.json and test-song.mid but no test-song.logicx passes preflight. The YAML is truncated, MIDI rendered with overwrite=True, and even an exception overwrites the report. Changing title bypasses the bundle check while keeping both common filenames. No Trash step.
- Test: In tests/test_song.py use FakeLogic, a tmp_path with sentinels and a failing load. Require refusal before any probe or change, including through a directory alias. Preserve prior files on explicit replacement per AGENTS.md.

### C3. A MIDI render can overwrite an unrelated file even with overwrite off
- Severity: high
- Where: core/song.py:1735–1751
- Evidence: With x.mid absent and x.mid.tmp already present, `mf.save(output + ".tmp")` writes through that name and replace removes it. Two writers also share that name. The destination check precedes rendering, leaving a second race.
- Test: Pre-create x.mid.tmp with sentinel bytes in tmp_path, render x.mid, assert the sentinel survives. Race two no-overwrite writers and allow one publication. Require private staging and safe replacement semantics.

### C4. Position readout sends a raw shortcut with no open document
- Severity: high
- Where: core/transport.py:104–126,148–152 and utils/macos_bridge.py:1375–1418
- Evidence: With Logic running, zero documents and no Go To window, transport position activates Logic and sends key code 44. The first window check is after the key. The shared guard in send_shortcut never runs. LOGIC.md hazard 16 documents persistent disabled menus.
- Test: Capture the AppleScript in a bridge fake and require a same-script document guard before any key. Verify the window still owns focus before Escape. Do not deliberately reproduce hazard 16 live.

### C5. Two audio commands explicitly disable the menu guard
- Severity: high
- Where: core/audio.py:200–217,924–937 and utils/macos_bridge.py:694–704
- Evidence: Import Audio and Export All Tracks pass `check_enabled=False`, which emits a click even for a disabled item. Import waits then sends a shortcut. Export waits for a panel with no disabled-item recovery. LOGIC.md:134 explains stale flags, but hazards 5 and 16 require a safe route when disabled.
- Test: Stub a disabled item and a late panel. Assert no disabled press, no duplicate invocation and no open menu. Use measured recovery or stop with an actionable failure.

### C6. A late export panel can overlap scratch project closure
- Severity: high
- Where: core/audio.py:927–939 and core/octave.py:117–125
- Evidence: If wait_for_panel times out at 10 s and Export appears at 11 s, the cancel block has never been entered. fill_file_panel is outside it too. The probe finally requests a close while that modal may own the menu action. This recreates the ordering risk in hazards 14–15. A new crash is unproven.
- Test: Use a delayed fake panel and inject a fill failure. Assert positive panel dismissal before any document change, or a hard stop preserving the document if dismissal is uncertain. Check ownership on a partially successful import too.

### C7. Probe and patch fallback swallow safety failures
- Severity: high
- Where: core/octave.py:69–79, core/song.py:1825–1827,1846–1860 and utils/macos_bridge.py:105,548
- Evidence: I supplied a measure function raising ScreenLockedError("locked"). prepare returned a warning ending “written for the keys norm”. Its blanket catch also accepts close failures. The patch retry catches RuntimeError, including LogicAlertError and ScreenLockedError, and attempts another sound. The norm stub at tests/conftest.py:50–60 hides the real lifecycle.
- Test: Parameterize tests/test_octave.py with a locked screen, unknown alert and failed scratch close. Require propagation and zero further actions. Keep recoverable acoustic misses separate and prove cleanup before continuing.

### C8. Mackie teardown can close during transient Pan text
- Severity: high
- Where: core/mix.py:117–125 and core/mcu.py:454–459,637–646,1421–1424
- Evidence: A fake LCD showing PN and “Pan/Surround parameter” takes the early return without waiting for names. A wait that exhausts three seconds also returns normally. _leave swallows errors and closes either way. Hazard 19 records a failed next connection after an early close.
- Test: Feed transient text then names with PN already set, and separately simulate a timeout. Require confirmed restoration before normal disconnect and an explicit safe recovery on timeout. Test with fake ports only.

### C9. Two sessions can own the same surface concurrently
- Severity: high
- Where: core/mcu.py:323–341,1437–1460 and utils/coremidi.py:81–104
- Evidence: Two starters read the same expired last-close timestamp before either closes. Both call _new_port with the same name. The packet lock belongs to one object. It cannot serialize clients. Whether Logic installs another unit in this race is unverified.
- Test: Synchronize two fake constructors at the port factory. Require at most one live owner across processes, including retry and exceptional exit. Keep the measured reconnect gap after release.

### C10. Missing MIDI tracks and inconclusive checks become full verification
- Severity: high
- Where: core/audio.py:986–1029, core/analysis.py:756–773 and logic_pro_cli.py:761–766
- Evidence: Supply two MIDI note tracks and one live track with one arbitrary non-silent stem. A count mismatch sets `midi_tracks = []`. The remaining track gets no note checks, all([]) succeeds, and `passed: not failures` yields “All parts verified” even under --strict. A hat-only inconclusive result also adds no failure.
- Test: Fake the export and headers for this mismatch, zero live tracks, an unclassified drum and an inconclusive hat. Require explicit incomplete coverage and no full-success message or strict success. Distinguish level-only requests from note verification.

### C11. Truncated melodic and FX stems pass with missing events
- Severity: high
- Where: core/analysis.py:559–585,598–601,725–741
- Evidence: I ran check_melodic(A(tone(440,1)), [(0,69),(2,60),(3,62),(4,64)]). It returned hits=4, pitch_match=1.0 and passed=True. Three onsets are beyond EOF and contribute no measurement. check_fx on A(0.3*np.arange(44100)/44100) with spans [(0,1),(5,6)] returned one hit, rise 17.9 dB and passed=True.
- Test: Assert both examples cannot pass. Record expected, measurable and missing windows by section, including a silent final hook. Do not discard missing evidence before aggregation.

### C12. A sustained tone verifies four nonexistent kicks
- Severity: high
- Where: core/analysis.py:414–425,464–466
- Evidence: I ran check_drums(A(tone(80,1)), [(t,36) for t in (.2,.4,.6,.8)]). A continuous sine returned low_share=1.0, rise_db=0.0 and passed=True. The low-frequency check tests timbre and only rejects absent or negative-infinite rise.
- Test: Require the continuous negative control to fail. Compare against actual isolated hits, including long tails, and calibrate onset evidence on held-out kits before selecting a threshold.

### C13. A hat alone can certify a missing crash, including the new ring check
- Severity: high
- Where: core/analysis.py:437–458,473–492 (#27)
- Evidence: I gave 42 and 49 the same onset at 0.5 s with only one 50 ms 8 kHz burst. Both report solo_hits=1 and pass. For the layered path I put 250 ms 80 Hz kicks at 0.25 and 1.25 s (amplitude .4), an 8 kHz open hat (.12, 250 ms) only on the first, and no crash. MIDI [(0.25,36),(0.25,46),(0.25,49),(1.25,36)] gave ring_db=95.5 and a passing crash. The reference lacks the hat.
- Test: Assert neither fixture proves a crash. Match simultaneous pieces and decay windows or report insufficient evidence. The 12 dB separation on Dusty Fingers and Neo Soul in LOGIC.md:564–570 does not identify the source of unrelated high-frequency energy.

### C14. An octave probe can cache noise or a wrong pitch as a measured shift
- Severity: high
- Where: core/analysis.py:517–537,583–615 and core/octave.py:126–134 (#29)
- Evidence: For written 60, _sounding_note(tone(130.8,1)*1e-9,44100,{0:[60]}) returned 48. A 1 kHz sine returned 36. Any top > 0 qualifies, even spectral leakage. A pure 880 Hz stem against MIDI 69 passed with pitch_match=1 and sounding_note=69. The upward search limitation was known, but the false numeric certainty can persist into later specs.
- Test: Reject inaudible and unsupported candidates before save. Test wrong pitch, noise, ±12, −24 and mixed octaves against independent frequencies. Require evidence across probe notes and uncertainty when the register cannot be resolved. Rounding an injected 71 in tests/test_octave.py does not exercise the estimator.

### C15. Skipping verification can yield an unlabeled success
- Severity: high
- Where: core/song.py:1918–1928,1943–1948 and logic_pro_cli.py:362,378–385
- Evidence: With verify=False, matching markers and a passing bounce, the result has ok=True, no verify field and no “not verified” label. The CLI emits that dictionary as-is. The same happens with both bounce and verify disabled.
- Test: Use tests/test_song.py:502 run_build with verify=False and check both output modes and persisted JSON for an explicit “not verified” state, separate from construction success.

### C16. Build success ignores failed fader readback and drops bounce warnings
- Severity: high
- Where: core/mcu.py:1513–1529, core/song.py:1897–1909,1931–1946 and core/audio.py:808–823
- Evidence: After two attempts set_fader can return verified=False. A requested −6 dB master read back at 0 is stored but never warned about or tested by ok. A bounce warning about the wrong format is discarded when the report selects three fields. FakeLogic.fader at tests/test_song.py:491–494 always echoes its target.
- Test: Inject failed strip and output readbacks and a non-silent bounce with a settings mismatch. Require requested/actual warnings and no claim that failed moves were applied. Preserve child warnings in the report.

### C17. Mutable Drummer cache changes an identical spec’s MIDI
- Severity: high
- Where: core/drummer.py:55–78,85–99, core/song.py:1239–1246,1576,1623,1741–1745 and logic_pro_cli.py:335–350
- Evidence: I rendered the same seed-1 trap spec twice with one-bar Trap/140 fixtures, notes [[0,.25,p,90],[2,.25,38,100]]. Changing only cached p from 36 to 38 changed SHA-256 prefixes from 726282324e5d to 6c8b2a750b39. The spec never pins the performance. A refresh between the independent bass, CC11, bend and drum reads could even mix takes. from_midi accepts any Drummer prefix under the requested style.
- Test: Pin the performance or reject a changed source on replay. Validate identity and contents, snapshot once and test cache replacement during rendering. Include a wrong-style track and the colliding :g keys 120.0001 and 120.0002.

### C18. Concurrent octave writes lose measurements and malformed entries stop briefs
- Severity: medium
- Where: core/octave.py:31–53,72,79 and core/song.py:602–607
- Evidence: Writers A and B both read {}. A saves patch A, B publishes its stale map containing only B. Interleaving the two writes before either rename also leaves only one shared .tmp to rename. A truncated JSON file or {"Cloud Bass": {}} raises before the probe exception handler.
- Test: Barrier two temporary-cache writers and retain both entries. Inject malformed JSON, a missing shift and an implausible shift. Require safe recovery with a warning and remeasurement, never a silently trusted transpose.

### C19. Session locking loses updates made by another session
- Severity: high
- Where: core/session.py:46–68,81–93,98–104,133–143
- Evidence: I created x=Session() and y=Session() on the same empty temp home, then x.update("a",project_name="New") and y.update("b",position="2 1 1 1"). Reopening gave project_name=None. The lock protects writing an already-stale snapshot. An unlocked reader can also see the truncated file and rename it as corrupt. This can erase project identity and loop provenance.
- Test: Repeat with project_path and loops. Require preservation or an explicit stale-write failure. Interleave a read during save and require a complete version without spurious corruption recovery.

### C20. 808 consumes the tempo match and glides are reported as ignored
- Severity: medium
- Where: core/song.py:479–482,793–795,811–826 (#30–31)
- Evidence: “dark trap with 808 glides at 150 bpm” returned 145 BPM with “not followed … 808, glides, 150, bpm”. re.search stops on 808 and rejects it without looking for 150. The spec nevertheless enables glides. The grid version without a tempo emitted 504 pitchwheel events while claiming the words were unsupported.
- Test: Assert explicit BPM wins before or after 808. Test “no 808” separately. Report actual glide enablement, absence or unmet intent, including a patch with insufficient range.

### C21. Negation turns multi-word instruments back on and reuses consumed words
- Severity: medium
- Where: core/song.py:404–451,665–666 (#31–32)
- Evidence: “no acoustic guitar r&b” selected Classical Acoustic Guitar. “r&b without electric piano” selected Classic Suitcase Mk IV as the requested family. The negative scan only recognizes individual tokens. “rnb no drum beat” sets both only and drop to drums, then raises “leaves no part to play”. “rnb, no pads, guitar” removes the positive guitar request because punctuation was discarded.
- Test: Test these phrases, a coordinated negative list and a positive following clause. Resolve phrase boundaries and negation once, keep consumed spans out of positive and only matching, and distinguish ambiguous requests explicitly.

### C22. Two instruments mapped to keys produce a false installation diagnosis
- Severity: medium
- Where: core/song.py:673–675,752–766,798–802 (#32)
- Evidence: “guitar and piano r&b” with every sound installed returned Studio Grand and claimed none of the guitars were installed. Both families use the same “asked keys” dictionary entry, so piano replaces guitar before lookup. “guitar r&b no piano” drops the guitar part entirely because piano is also a whole-role alias.
- Test: Reverse the word order and test both examples with every candidate installed. Preserve family requests independently, honor explicit compatible exclusions and disclose an actual arrangement conflict if only one voice fits.

### C23. Omitted roles still require an installed sound
- Severity: medium
- Where: core/song.py:704–710,798–803 (#31)
- Evidence: With resolved bass empty and available drums, both “pop drums only” and “rnb no bass” raised LookupError for bass. The unconditional role loop runs before exclusions. tests/test_brief_parts.py:12–19 always supplies all three core roles.
- Test: Parametrize missing omitted bass, drums and keys. Require a playable requested subset, and keep failure for a missing required sound.

### C24. The requested drums-only beat schedules long empty sections
- Severity: medium
- Where: core/song.py:108–118,779–782,798–803,1628–1631 and genres/pop.yaml:25–35 (#31)
- Evidence: “make a drums beat at 120 bpm grid” produced a 60-bar file with its first drum at beat 16. Bars 45–52 have no notes either. With no other parts, the inherited intro and bridge schedule 8 and 16 seconds of empty score. The original phrase selects the same sections and play list with Drummer. The existing test only checks tempo and render completion.
- Test: Inspect note ticks and markers in tests/test_brief_parts.py. Require a beat at the intended start and no unintended empty sections after filtering, preserving explicit rests. Exact rendered tail length needs Logic.

### C25. Pop’s diatonic filter restores the rejected bank
- Severity: medium
- Where: core/emotion.py:227–233, genres/pop.yaml:22–25 and tests/test_emotion.py:349–358 (#28)
- Evidence: “pop dreamy ballad” returned C major, Imaj7 II7 IVmaj7 Imaj7. D7 contains F♯. When all choices fail, `or bank` silently restores them. Seed 1 also escaped in dark, tense and angry. The diatonic test exercises romantic only.
- Test: Exercise every emotion against the declared scale and actual rendered tones. Require an in-key alternative or an explicit unsatisfied constraint. Borrowing can be intentional in profiles that permit it.

### C26. Inversion indexing puts the seventh under a requested fifth
- Severity: medium
- Where: core/theory.py:42–44,89–97 and core/midi.py:46–51
- Evidence: roman_to_chord("V11/5","C major") returned G11/F instead of G11/D. V11/7 raised despite F being present. The 11th omits its third, so the fixed tuple index identifies the wrong degree. I6/7 also returned C6/A for a chord with no seventh.
- Test: Assert fifth and seventh pitch classes independently for dominant 11, minor 11, diminished seventh, added sixth and suspended chords. Reject genuinely absent degrees.

### C27. Validated glide specs can silently omit bends or use the wrong range
- Severity: medium
- Where: core/song.py:266–271,885–889,1323–1328,1673–1676,1846–1859 (#30)
- Evidence: On “trap grid” replace the bass sound list with ["Deep 808 Bass","Chrome 808 Bass"]. Validation passes. I measured first bend −5461 at beat 20. That is about −8 semitones on Deep and −32 on Chrome if the first load fails. With ["Mystery"], glides remains true, octave hops remain enabled and part_bends returns []. The generated brief filters ranges, edited YAML bypasses that filter.
- Test: Force the second load in a fake build. Require compatible verified range, follow behavior and register across candidates or explicit refusal before rendering. Compare the actual fallback trajectory with the intended interval in Logic.

### C28. FX ignore validated play and transpose instructions
- Severity: medium
- Where: core/song.py:863–882,1541–1564,1587–1593,1603–1604
- Evidence: I set play=[] and transpose=12 on the “rnb grid” swell. Validation succeeded. part_notes returned MIDI 60 at beats 94, 190 and 254. The early FX return bypasses both controls. The ramp path independently visits every transition.
- Test: Test excluded transitions and paired note/CC output. Honor supported controls consistently or reject unsupported ones during validation.

### C29. An empty progression passes validation then divides by zero
- Severity: low
- Where: core/song.py:906,972–980,1637
- Evidence: I set progression=[] on “rnb grid”. validate returned the spec. part_notes for Keys raised ZeroDivisionError at b % len(prog). A build can already have run scratch work and written YAML by then.
- Test: In tests/test_song.py assert a clear ValueError during validation, before any output or live step. Cover empty sections and parts alongside the progression.

### C30. The organ availability test checks a palette that no longer ships
- Severity: low
- Where: tests/test_emotion.py:276–310, genres/rnb.yaml:19, core/song.py:619–624,718 (#27, #32)
- Evidence: The test places Soul Organ third and proves it is reachable on non-romantic briefs. The current YAML places it fifth. With all patches available, _rotate slices names[:3] and the organ cannot be selected for an unqualified R&B brief at any seed. The positive control cannot distinguish avoidance from ordinary truncation on the real palette.
- Test: Test the shipped candidate order and a reduced catalogue where the organ actually enters contention. Demonstrate romantic filtering changes the eligible set under identical availability. Keep explicit organ requests separate.

### C31. Played timing reintroduces overlapping notes on the same pitch
- Severity: medium
- Where: local auto/chord-feel core/song.py:1751–1795,1808–1815 and core/midi.py:274–278
- Evidence: I rendered “dark trap with 808 glides grid” and read the file with mido. Hat 42 has note-ons at ticks 10322 and 10377 before offs at 10382 and 10437. Motif 79 has ons at 3368 and 3833 before offs at 3848 and 4193. The merged render had zero such overlaps on both tracks. Independent shifts undo the roll bounds at song.py:1192–1198. An old off may cut the retrigger on playback.
- Test: Sweep absolute events by channel and pitch after PPQ rounding. Require safe retriggers, positive lengths and deterministic bytes. Confirm the sounding roll and motif in Logic. tests/test_feel.py tests isolated groups only.

### C32. Played timing moves the hook into a protected break
- Severity: medium
- Where: local auto/chord-feel core/song.py:1484–1500,1714–1728,1789–1795,1813
- Evidence: “boom bap grid” plans silence from beat 78 up to beat 80. I read kick 36, hat 42 and crash 49 at tick 38399, one tick before 38400. The merged file has no onset in that interval. The final shift follows break enforcement. The following bass stays on the old plan. This is a boundary violation, with no claim that one tick is perceptible.
- Test: Assert protected intervals in final MIDI, including note ends, first downbeats after drops and the matching bass/CC11/bend events. Keep deliberate pocket offsets outside reserved silence.

### C33. A silent verse and a single tone can satisfy the mix checks
- Severity: high
- Where: core/analysis.py:674–696 and core/song.py:1918–1938,1943–1946
- Evidence: At 120 BPM, two one-bar sections starting at beats 0 and 4, I supplied two seconds of zeros then tone(80,2). section_energy reported −120 and −16.99 dBFS, rise 103.01 dB, passed=True. Given passing stems and markers, this non-silent file satisfies every remaining audio condition even if the entire scheduled verse and all hook instruments except bass vanished from the bounce. Conversely, an intentional equal-level lift fails the build.
- Test: Pair valid stems with this substituted bounce and a populated verse. Require a mismatch. Test a deliberate empty bar separately. Keep section contrast descriptive unless the spec requires a rise. Report isolated presence and evidence of contribution to the delivered mix separately.

## Part 2. Alignment audit

**Verdict.** The harness can arrange instrumental MIDI and drive selected Logic operations. It cannot yet establish that the delivered mix contains the requested performance. It also lacks the phrase-level decisions a singer or rapper needs. The first acceptance test should be whether a specific brief survives into the sound the listener receives. A successful command, a plausible chord symbol and an isolated frequency band answer different questions.

### Logic Pro coverage

The capability inventory follows the [Logic Pro for Mac guide](https://support.apple.com/guide/logicpro/welcome-lgcpe355f8be/mac). The evidence is the registered command surface at d67b973. **Covered** means the named bounded workflow is available end to end, **partial** means some operations exist and **missing** means no command implements that operation. Line references here are to logic_pro_cli.py unless qualified. A patch name, an internal helper or a saved-project description does not establish editor control.

| Capability | State | Command evidence and limit |
|---|---|---|
| Create, open, save, list and close projects | Covered | project new/open/save/list/close/info, 165–272. C1 applies. |
| Project templates and alternatives | Partial | project explain --alternative and project diff, 239–264. No template selection, save-as-template or alternative management command. |
| Tracks and track stacks | Partial | track add/list/select, 432–442,475–492. No general reorder, duplicate, freeze, delete or stack-member editing. |
| Regions and arrangement editing | Partial | project regions, midi import --at --track, audio import, sounds place, 221–228,639–696,889–907. No general split, trim, loop, fade or join. |
| Transport and recording | Partial | transport play/stop/toggle/record/goto/position/status, 391–421. State can be harness-tracked. No take comping or punch workflow. |
| MIDI file creation and exchange | Covered | midi create/inspect/import/export, 502–566,629–677. Notes, chords, drums, programs and SMF exchange. |
| Piano Roll, Event List and MIDI transforms | Partial | midi create and export permit reconstruction. No in-place note selection, duration correction or arbitrary controller editor. |
| Quantize, groove and Smart Tempo | Partial | midi create --swing/--humanize/--ghost-notes, 537–548. No live region quantization, groove extraction/template transfer or tempo mapping command. |
| Track and region automation | Missing | No lane, point, mode or curve commands. Generated CC11/74 and pitchwheel in core/song.py:1306–1328,1567–1593 are MIDI events. |
| Channel levels, pan, mute and solo | Covered | mix status/set and surface fader/pan/set, 955–1019,1080–1097,1170–1182. See C8–9 and C16. |
| Sends, buses, auxes and sidechains | Partial | mix send --bus/--level/--slot/--remove, 1036–1060. Bus sends can create an aux. No arbitrary I/O graph or sidechain selector. |
| Inserts and plug-in parameters | Partial | mix insert, fx add/params/set, 1062–1078,1101–1168. Empty slots and exposed surface pages. No general replace, bypass, reorder or plug-in editor. |
| Smart Controls | Missing | No mapping, assignment or Smart Control command. fx set addresses exposed plug-in parameters. |
| Drummer and Session Players | Partial | track session-player --style/--to-midi, song drummer, 335–354,444–461. No full player editor for intensity, fills or complexity. |
| Step Sequencer | Partial | midi pattern/pattern-region/pattern-diff and create --pattern, 532–536,568–614. Can load a four-bar region with assigned shortcut. No arbitrary live row, gate or step editing. |
| Live Loops | Missing | No cell, scene, trigger, queue or performance capture command. Pattern region creation targets Tracks. |
| Apple Loops | Partial | sounds index/search/info/place, 799–855,889–907. Search, placement and transpose. No browser audition or authored loop-library workflow. |
| Sampler and Quick Sampler | Missing | No audio slicing, zones, key mapping or sample import into either instrument. sounds load, 857–871, recalls patches. |
| Alchemy | Missing | No source import, synthesis, morph or modulation routing command. Generic patch loading alone. |
| Chord Track and Chord ID | Partial | track chords-fill analyzes MIDI via assigned shortcuts, project chords reads back, 230–237,464–472. No general edit or exposed audio analysis route comparable to [Apple’s region analysis](https://support.apple.com/en-az/guide/logicpro/lgcp4993e80c/mac). |
| Flex Time and Flex Pitch | Missing | No transient anchors, warp, pitch correction, vibrato or drift commands. |
| Stem Splitter | Missing | audio stems, 739–748, exports existing tracks. No separation of a mixed source. |
| Mastering Assistant | Missing | No analyze, style, apply or readback command. A static output fader is the build’s headroom step. |
| Arrangement track | Missing | No Logic arrangement section editor or move/copy operation. song render emits SMF markers. |
| Markers | Partial | song render/build and midi inspect/export, 310–321,356–385,629–677. Generated section names and readback at core/song.py:1414–1425,1911–1917. No arbitrary project marker editor. |
| Tempo, meter and key changes | Partial | project new, midi create --tempo/--key/--time-signature, midi import --import-tempo, 165–177,502–532,639–662. Global settings and import only. No authored change map or ramps. Song specs enforce 4/4. |
| Stereo bounce and track export | Covered | audio bounce with range, PCM settings and optional MP3, audio stems, midi export, 664–677,698–748. Proof of completeness is separate. |
| Audio proof and delivery QC | Partial | audio inspect/analyze/verify, 729–790. C10–16 and C33. No integrated loudness, true peak or stereo translation gate in the build. |
| Score, video, surround and Atmos | Missing | No notation editing, picture sync, object panning or immersive delivery command in the command registry. |

### Producer quality and genre conventions

I compared arrangements, event timing and patch choices against the project’s own HIPHOP_RNB.md §§1–3 and the production references below. These are reference techniques, not universal rules. LISTENING.md records Copper Wire reading as chill instead of heartbreak and the H1 batch lacking accompaniment. Those listens predate these changes. I did not listen to new renders.

**What repeats.** For the five seed-1 grid briefs below, two successive renders per version were byte-identical with the same inputs. The everyday risk is mutable inputs (C17), not evidence of clock seeding. For each first hook I counted counter attacks satisfying `motif.start <= attack < motif.start + motif.length` on the planned notes. All three focus genres put **11 of 11** attacks inside a held motif. This metric measures simultaneous writing, not perceptual masking. Pop generated neither line.

| Full grid brief | Score at seed 1 | First lift and what the listener is offered |
|---|---|---|
| heartfelt guitar r&b love song grid | 72 bars, 76 BPM, B♭ major, ii7 V7 Imaj7 IVmaj7 | Bar 25. Guitar, bell, flute and pad share the hook. “heartfelt” remains unused. |
| dark trap with 808 glides grid | 64 bars, 145 BPM, C minor, i ♭II VII i | Bar 5. 504 wheel events across the song, 56 nine-event ramps. This counts instructions, not heard slides. |
| boom bap grid | 56 bars, 88 BPM, G minor, i7 iv7 | Bar 21. Two chords cycle underneath the same harp cell and flute response. |
| pop ballad grid | 60 bars, 72 BPM, C major, I V vi IV | Bar 17. Three core roles and three transition tracks, no recurring melodic lead. |
| make a drums beat at 120 bpm grid | 60 bars, 120 BPM, C major metadata | Bar 17. Only drums, with 12 empty bars across intro and bridge. |

**R&B.** genres/rnb.yaml:5–43 sets 56% swing, free bass, soul kits, guitar/EP and a pre-hook. In core/song.py:373–393,1334–1344,1408–1411 the bass repeats root–fifth–root–octave and keys sustain one chord per bar. Slash basses exist but repeating a bass note for the fifth does little to connect phrases. A 72-bar ballad gets the same harmonic pace through the bridge and finishes on the hook. Unqualified seed-1 R&B in E minor even falls back to a generic bank (song.py:695–701). The guitar preview staggers attacks but this rhythm gives it no offbeat upstrokes. Try sparse fingerpicked answers and a darkened backing that yields to a close lead, then open the response in the hook. [Shebib’s account of “Headlines”](https://www.soundonsound.com/techniques/noah-40-shebib-recording-drakes-headlines?lang=en) describes vocal responses and separate music/vocal balance. The build has no such vocal relationship.

**Trap.** genres/trap.yaml:5–48 and core/song.py:172–174,1171–1199,1282–1328 implement the fast clock, half-time clap, velocity ramps and kick-following bass. [MusicRadar’s trap breakdown](https://www.musicradar.com/news/beginners-guide-to-trap) describes the contrast between sparse low end and rapid percussion. Here a roll repeats one pitch, bass changes mostly follow bar roots plus alternating lift hops, and long holds stop by rule. No pitched roll contour, deliberate bass-only pickup or contrasting second-half drum kit. The intro goes straight into hook one. A repeating riser does not make the last hook a new event. Try a sparse first hook, then one pitched roll answering a bass pickup before the last hook. Measure the actual glide and clap gap per patch.

**Boom-bap.** genres/boom-bap.yaml:5–42 chooses 57% swing, dusty kits and soul bass, yet kick following bypasses its own written bass pattern. Keys strike twice a bar and default briefs place no samples (song.py:374,386,788,1620–1626,1672–1678). A Drummer keeps its own feel, so 57% is not guaranteed on its hats (1710–1713). [Dan Charnas describes straight hats against an early snare](https://www.okayplayer.com/dilla-time-author-dan-charnas-on-why-j-dilla-is-in-a-league-of-his-own/656760). One early/late control approximates a displacement. The absent decision is a repeating, part-specific pocket coordinated with a pitched sample chop and a bass answer between kicks. Try a self-recorded soul phrase with a different slice ending every fourth bar.

**Pop.** genres/pop.yaml:5–38 defines lead and pad candidates but no default layers. The keys attack every quarter, bass repeats eighths, and the ballad flag changes tempo and breaks while retaining those rhythms (song.py:377,388,684–685,733–735,828). Verse, pre, chorus and bridge labels do not produce a new chorus tune. The unlayered lift doubles the highest chord tone (1697–1703). Try an identifying pickup, one held-back response and a final-chorus harmony stack, as in [Sound On Sound’s backing-vocal techniques](https://www.soundonsound.com/techniques/crafting-perfect-pop-backing-vocals). Pop remains a regression case while Phase H prioritizes hip hop and R&B.

**Dynamics, mix and feel.** The preview uses a seeded ±3 ms drum shift, ±6 ms keys shift, 9/6 ms guitar spacing, keyboard roll and velocity shaping. Following bass stays fixed. Random spread does not express where a phrase leans, and the first candidate’s name selects the articulation even on fallback. C31–32 identify actual MIDI regressions. On main, verse velocity scaling, bass gating, fills, build bars, breaks and CC ramps create some contrast. The same progression restarts every section, the motif repeats every two bars, and the counter reads chord position rather than foreground occupancy (song.py:1372–1401,1437–1474,1637,1682–1691). There is no input vocal, lyric rhythm, sung topline or listener preference model in that decision.

The mix sets static role levels and −6 dB output (song.py:55,789–792,1870–1908). Trap puts drums and bass at 0, R&B leaves keys at 0, and the same generic motif/counter targets recur. No measured gain matching between patches, pan plan, vocal carve, bus processing, send throws or mix rides are called by the builder. Stereo information is averaged in core/analysis.py:135–140. A louder hook can still mask every word. The benchmark is whether listeners can follow the lead and recognize the intended feeling at matched loudness.

**Ownership and test debt.** At 1,949 lines on main, core/song.py interprets words, resolves the catalogue, chooses orchestration, writes gestures, runs Logic and decides success. The demonstrated cost is conflicting decisions across those stages. The parser has separate vocabularies for negative and positive phrases. The spec and brief enforce different bend rules. Bass generation recursively reads drums and gets repeated for controllers. Section names collapse repeated occurrences in drum_stats (944–946,965) and loop placement (1863–1866). In the R&B fixture “hook” resolves to bar 65 for placement while stats describe bar 25. Give each occurrence a stable identity, keep patch capabilities with the selected sound and derive notes, controls and proof expectations from the same performance. Test exported events and independent negative signals at those boundaries. Keep the existing measured values tied to LOGIC.md. The 10% octave ratio, first 40 onsets and 1 dB hook rule need negative controls and held-out material before they can support stronger claims.

### Ten highest-value next steps

In priority order. These are proposed acceptance tests for Claude, with fresh disposable projects outside the user’s song folders. No test song below has been made. Apply ROADMAP.md:36–54’s crash budget to new GUI paths. Use isolated stems, matched-level comparisons and blind listening for artistic claims.

| Rank | Change and listener benefit | First Logic probe | Proof and test song |
|---|---|---|---|
| 1 | Protect the take and the session (C1–9, C19). Losing a performance is irreversible. | In scratch projects confirm modified state, document identity, panel dismissal and stable Mackie names. Simulate stale documents, locks and delayed panels in fakes first. | **Safe Return**, an R&B take. Preserve sentinel hashes and the unsaved edit, refuse a second owner, and record zero unintended actions, open panels or crashes across 20 clean cycles. |
| 2 | Require evidence for every expected part (C10–15, C33). A missing bass or hook must be visible before delivery. | Export a known arrangement, then controlled variants with a muted hook, dropped track, absent crash and truncated tail. Determine exactly what the export includes pre/post fader. | **Missing Eight**, trap. Match each planned track, section and event window. Every planted omission must fail or explicitly remain unverified. Compare aligned full and part-muted bounces against repeat-bounce variation. Keep a clean control. |
| 3 | Preserve brief intent through sound selection (C20–25). The requested instrument, absence, tempo and starting beat define what the listener ordered. | Confirm the guitar, EP and drum kit by Library readback and inspect the start and end of a drums-only bounce. | **One Twenty**, 120 BPM drums, and **Nylon Letter**, guitar R&B without piano. Assert bar-one drums, no unrequested empty section, exact tempo, selected patch IDs and zero excluded tracks. Test reordered phrases against a reduced catalogue. |
| 4 | Make the chosen performance replayable (C14, C17–18, C27). A revision should keep the original groove and bass register. | Compare saved and reloaded Drummer exports, play known notes through primary and fallback patches, and measure pitch at zero, quarter and full wheel. | **Recall Lane**, 150 BPM trap. Re-render from the saved inputs after a cache refresh. Require identical SMF hashes or an explicit unavailable-source error. Compare every eligible bend’s direction, interval and arrival against the chosen patch’s measured response. |
| 5 | Preserve articulation and pocket through export (C31–32). A roll should land without choking the next note. | Round-trip a retrigger, guitar stroke, early clap and hard stop via MIDI export and stems. Measure onset offsets and patch release separately. | **Loose Thread**, boom-bap, plus **Wire Roll**, trap. Count zero unintended same-pitch overlaps and reserved-gap intrusions. Plot kick, hat, snare and bass timing against the plan. Blind-compare one timing change at a time. |
| 6 | Write for a vocal phrase. Leave openings so the answer is heard and the words remain intelligible. | Place a self-recorded guide take, locate phrase boundaries and compare vocal-plus-backing and backing-only bounces for alignment. | **Answer Late**, slow R&B. Mark protected phrases and intended unisons. Reduce the seed-1 hook’s 11/11 collisions to zero unplanned overlaps, keep an audible answer and blind-score lyric intelligibility and hook recall. |
| 7 | Give each section occurrence a purpose. The last hook should sound like a payoff. | Verify repeated marker positions, transition alignment and whether section edits preserve pickups across a tempo change. | **Third Time**, R&B. Read all three hooks back at their actual bars. Preserve the signature phrase, change a named ending or orchestration each time, vary bridge harmony and compare eight-bar pitch/rhythm fingerprints ignoring velocity jitter. Ask which return felt strongest. |
| 8 | Separate kick, 808 and hats by sound and timing. Preserve the low end on a phone and in mono. | Isolate kit pieces, measure kick decay and patch response to CC11, then test a bass pickup, controlled saturation and sidechain routing if safely accessible. | **Low Signal**, trap. Compare sub level at every clap, kick/bass overlap and mid-bass harmonics with and without processing. Verify pitched-roll contours and compare bass recognition in level-matched mono and small-speaker renders. |
| 9 | Automate a vocal-aware mix and verify delivery (C16, C33). Let the hook widen without requiring a volume jump. | Determine which EQ, pan, filtered return and send moves survive save/reopen. Test automation against static MCU moves and measure actual stereo output. | **Near Water**, R&B. Read back all targets, measure vocal-band masking, low-band correlation, integrated loudness, true peak and mono loss against a dry reference. Verify the requested file format. Blind-test verse clarity and chorus lift at equal loudness. |
| 10 | Build a sample-led alternative and learn from blind choices. A new title should change more than the patch order. | Probe Quick Sampler slicing and MIDI triggering on an original phrase, then render two eight-bar variants with one controlled change. | **Paper Cut**, boom-bap. Verify each slice onset, source ownership, tuning and a bar-four turnaround. Log three anonymous matched-level preferences, predict a held-out pick before revealing it and report the result even when wrong. |

## Response (Claude)

Answered in batches, one PR each (tracker: `logic-pro/agent-harness/X1_FINDINGS.md`). Batch 1,
safety, is on `auto/x1-safety`. Every test named below lives in `tests/test_x1_safety.py` and
failed before its fix. Crash count stayed at 3 through the live checks. Batches 2–5 (C10–C18,
C20–C33) are answered below as each one lands.

**C1. Fixed** (3e14162). Reproduced by `TestC1Close`: a stale session path, a dirty default
close, two documents with no session project, and a scratch path that isn't open. Each of
these used to close something; now each raises and closes nothing.
`close_project(session, save, discard, path)` closes only the named or session document, or
the only one open. A modified document needs `--save` or `--discard` (`--no-save` is kept as
an alias). The octave probe and the Drummer harvest close their scratch project by its path,
with explicit discard. Live: the probe closed its scratch project this way.

**C2. Fixed** (d8bb23c). Reproduced by `TestC2BuildFolder`, which used an `--out` holding
song.yaml and report.json, and an alias to a full folder. `song build` resolves the folder
with realpath and refuses any folder that isn't empty, before Logic is asked anything. Your
test also asked to "preserve prior files on explicit replacement"; that is moot now, because
there is no replacement mode at all.

**C3. Fixed** (d8bb23c). Reproduced by `TestC3RenderTmp`: a foreign `x.mid.tmp` was
overwritten, and a file that appeared during the render was replaced. `render` now goes
through `midi._atomic_save`, which writes a private `mkstemp` file. Without overwrite it
publishes with `os.link`, which fails if the name is already taken.

**C4. Fixed** (5f00cf8). Reproduced by `TestC4Position`. The Go To Position script now starts
with `bridge._REQUIRE_DOCUMENT`, and it sends Escape only if the front window is Go To
Position. Live: with no document open, `transport position` gave `NoDocumentError` (9003) and
sent no key. With Missing Eight open (2026-12-17) it read `1 1 1 1` / `00:00:00:00.00`.

**C5. Fixed** (b42e7d9). Reproduced by `TestC5MenuGuard`.
- Import Audio now sends only ⇧⌘I, which goes through the document-checked key script. The AX
  press of the item opens nothing on 12.4 (LOGIC.md, measured 2026-12-09), and the press is
  gone, so no late second panel is possible.
- Export All Tracks uses `project.trigger_menu_recovering`. That is a checked press; when the
  File menu is stale it relaunches Logic if one saved document is open, and otherwise raises
  `StaleMenusError`.
- Live: the octave probe's stem export opened its panel through the checked press.

**C6. Fixed** (b42e7d9). Reproduced by `TestC6LatePanel`: a panel arriving after the timeout,
a failed fill, and a close while a panel is open. Any failure after the press now calls
`_dismiss_late_export_panel`, which waits up to 15 s for the panel, cancels it, and waits for
it to go. If the panel can't be dismissed, the wait raises. `_close_document` refuses while
`bridge.open_dialog()` reports an AXDialog window or a sheet. That is your "hard stop
preserving the document".

**C7. Fixed** (7cef53d). Reproduced by `TestC7SafetyErrorsStop`. The new
`bridge.SAFETY_ERRORS` covers ScreenLockedError, LogicAlertError, NoDocumentError and
StaleMenusError.
- `octave.prepare` re-raises these errors, and also the new `ProbeCleanupError`, which a failed
  scratch close now raises.
- The sound fallback in `_build` re-raises them as well, so no second sound is tried.
- An acoustic miss is still only a warning.
- `test_measure_reports_a_failed_close_as_cleanup` exercises the real `measure`, which the
  conftest stub would otherwise hide.

**C8. Fixed** (54e14bd). Reproduced by `TestC8Teardown`.
- `ensure_pan_mode` now waits for the strip names even when the digits already read PN.
- `wait_names` returns whether the names came back, and running out of time is an error.
- On failure, `mix._leave` waits 5 s more for the names (`LEAVE_RECOVERY`). If they still
  aren't back, it closes, adds 5 s to the gap before the next connection, and returns a warning.
- Live (Missing Eight, 2026-12-17): about 15 surface connections back to back (faders, mutes,
  `mix status`), every value read back as set, no teardown warning.

**C9. Fixed** (54e14bd). Reproduced by `TestC9OneOwner`. A process that owns the port holds a
`flock` on `mcu.lock` from before the gap check until `close()`. A second process waits up to
`OWNER_WAIT` (120 s) and then raises `SurfaceBusyError`. The lock is also released when the
port fails to open. Live (2026-12-17): two `mix status` started 1 s apart ran one after the
other, and both read all 8 tracks.

**C19. Fixed** (ee7c9fe). Reproduced by `TestC19SessionLock`, using your x/y sequence plus
`project_path` and loops, and a reader in the middle of a write. `update`, `undo`, `redo` and
`reset` run in `Session._transaction()`. Each one locks `session.json.lock`, reloads what other
sessions wrote, applies its own change, and publishes with `mkstemp` and `os.replace`. A reader
therefore sees either the old file or the new one, and never takes a truncated file for
corrupt.

### Batch 2: verification (branch `auto/x1-verification`, stacked on `auto/x1-safety`)

Every finding below is reproduced in `tests/test_x1_verification.py` with your fixture. Each
test failed on the old code, except the controls, which must pass either way. The new
thresholds were run offline on the 24 songs already built, before and after the change; the
results are in `X1_FINDINGS.md`, "Calibration".

**C10. Fixed.** `audio verify` returns a `state`:
- `failed`: a check failed.
- `incomplete`: no failure, but a check could not decide (`inconclusive`), or a track got no
  note check (`unverified`). This covers a MIDI/Logic track-count mismatch, a track with no MIDI
  track, and a project with no tracks.
- `audible only`: no `--midi` was given, so only levels were checked.
- `verified`: everything else.

`passed` is true only for `verified` and `audible only`. The CLI prints "Verification
INCOMPLETE" for `incomplete`, and `--strict` exits 4 for `failed` and for `incomplete`. Drum notes
that no class judges are now a check of their own, `other`, which lists the notes. It passes only
when those notes are heard on hits of their own (which instrument plays them is not judged);
otherwise it is `passed: null`. In `song build`, `verification: incomplete` is reported but does
not by itself fail the build. Real Drummer kits play note 34, which no pad names, so most built
songs would otherwise fail for a part that is not wrong. Those songs now say "incomplete".

**C11. Fixed.** A note whose onset is past the stem's end counts as silent. Logic trims a stem's
silent end, so a truncated stem and a silent tail are the same evidence. The same goes for a
note under −70 dBFS in its loudest window. The part fails when more than 10 % of its notes are
silent, or 3 chords in a row are (`silent_notes`, `missing_notes`). Your
`check_melodic(A(tone(440,1)), …)` fails, and so does a silent final hook. An fx span that ends
past the stem's end fails (`missing_spans`). Your `check_fx` example fails. In the built songs, the
bass in each of the three Hold On To Me builds has one last note past the stem; that alone does not fail.

**C12. Fixed.** A kick also needs a median energy rise of at least 3 dB at its hits. The
continuous 80 Hz sine fails. Kicks with 0.3 s tails every 0.5 s pass, as does every kick in the
built songs.

**C13. Fixed.**
- A hit counts as a solo hat or cymbal only when that piece plays alone. One burst under 42 and
  49 now proves neither; both report `null`.
- The ring reference for a layered crash must hold every other note of the crash hit. A
  reference with more pieces only rings more, so the test gets harder, never easier. Your
  open-hat fixture has no such reference, so it reports `null` instead of `ring_db=95.5`.
- A ringing crash over matching kicks still passes. Every lift crash in the built songs still
  finds a reference.

**C14. Fixed.**
- A chord counts towards the sounding note only when it is audible (≥ −55 dBFS) and the
  shifted chord's harmonics hold ≥ 10 % of its energy. Noise and a wrong pitch hold about 0.1 %.
- Fundamental bands are ±3 %, under a semitone, so 1 kHz no longer reads as C6.
- The probe needs evidence from at least half its notes, and 70 % agreement on the octave;
  otherwise `measure` raises and caches nothing.
- An octave up is searched for when the written fundamental holds under 1 % of the octave
  above. Your 880 Hz stem against MIDI 69 now reports `octave_shift: 1` and `sounding_note: 81`.
- Tests cover inaudible, wrong-pitch, noise, ±12, ±24 and mixed-octave probes against the real
  estimator. The built songs' sounding notes are unchanged.

**C15. Fixed.** `report.verification` is one of `verified`, `incomplete`, `failed`, or
`not verified` (for `--no-verify`, with or without a bounce). It is written to `report.json` and
in `--json` output, and the human output prints "Built, NOT verified (--no-verify)".

**C16. Fixed.**
- A fader or St Out move whose readback fails is recorded with `applied: false`, added as a
  warning ("wanted −6 dB, Logic shows 0.0 dB"), and fails the build.
- `report.problems` lists every reason a build is not ok.
- Bounce warnings are kept in `bounce.warnings` and in the top-level `warnings`. Loop placement
  warnings also go to the top level.
- The FakeLogic fader in the tests can now fail its readback.

**C33. Fixed.** New check `mix_contribution`, which the build runs after the bounce when
verification ran. It fits one non-negative weight per stem (the fader), per 100 ms frame and
4 bands. It compares energy, not waveforms: stems and bounce are separate renders, and a
free-running synth renders a new waveform each time (a sample-level fit left −1 to −3 dB of
residual on half the built songs). Then, per section:
- A section fails when the stems play there and the bounce is silent, or when a band is more
  than 6 dB off the weighted stems.
- A stem holding at least 5 % of the stems' energy that gets no weight is "not in the bounce".

Your silent-verse bounce fails, and a bounce missing the keys stem fails. A deliberately empty
bar passes. The built songs pass: worst band gap 3.9 dB, and six stems under 1 % of the energy
are reported as too quiet to tell apart. The lift rule stays a requirement: the specs' hooks,
choruses and drops are written to lift, and the user asked for beats that drop out and come
back strong. An equal-level lift therefore still fails, by design.

**Live: Missing Eight** (2026-12-17, 6de63c4), your rank-2 test song. Trap, 141 BPM, 64 bars,
8 tracks, in `~/Music/Logic/Missing-Eight/`. The clean build is `verified` (8 of 8 parts), its
mix check passes (worst section 0.9 dB), and the crash count stayed 0. Then omissions were
planted against the same stems: 808, keys and counter muted in Logic and re-bounced, plus a cut
tail and 8 dropped bars made offline. A second clean bounce was the control.

| Bounce | Before | After |
|---|---|---|
| repeat (control) | passed, 1.2 dB | passed |
| 808 muted (41 % of the energy) | **passed**: fitted -31 dB, above the -40 dB floor | fails: 25 dB under its fader |
| keys muted | failed, intro only | fails: intro silent, keys 14 dB under their fader |
| counter muted (2 %) | **passed, nothing reported** | "not judged", a build warning |
| bars 61-64 cut | failed: outro -20.7 dB | fails |
| bars 45-52 silent | **passed**: section 2.9 dB | fails: bar 45, -14.3 dB |

So three holes were left in the C33 fix. Each one was reproduced with a failing test first
(`TestC33MixContribution`):
- **Per bar.** Each bar is judged for a band that falls short (8 dB). Frames where the bounce
  is silent but stems play are left out of the fit, so a dropped bar is blamed on itself only.
  A bar is not failed for holding *more* than the fit: Fast Lane's faint riser got weight 0 and
  read +16 dB in one intro band. The section rule still judges both ways.
- **Per stem, against its fader.** `song.set_level` gives each stem its fader readback plus
  St Out. A stem with at least 5 % of the energy fails at 10 dB under that level. On 26 built
  songs the 149 stems fit between -4.9 and +5.1 dB of it.
- **Reported, not silent.** A stem too faint to judge becomes a build warning.

The 26 built songs with stems all still pass. One more bug showed up: `mix status` (inserts)
left the drum track's plug-in window ("Trap Heat", `View:`) open, and the next `project close`
then refused (C6 working as meant). A surface connection now closes the plug-in windows it
opened and keeps any that were open before (`TestPluginWindowsLeft`; live: `mix status` leaves
none, and an earlier window was kept).

Not covered: an absent crash. The verify crash checks (C13) judge that from the stems, not from
the bounce.

### Batch 3: brief and song bugs (C20–C30), branch `auto/x1-briefs`

Each test below is in `tests/test_x1_briefs.py` unless named, and failed before its fix.

**C20. Fixed** (6222e98). `TestC20TempoAndGlides`. Every number from 40 to 250 is a tempo
candidate, and one marked "bpm" wins, so "... 808 glides at 150 bpm" gives 150. "glides" and
"no glides" are followed. When a glide can't be written, the brief says why: the genre writes
none, there is no bass, or the bass does not follow the kick. "808" is followed too. It warns
when there is no bass, or the bass sound isn't an 808.

**C21. Fixed** (8f063bc). `TestC21Negation`. Words keep their trailing comma, so a "no" list
ends at a clause end ("rnb, no pads, guitar" keeps the guitar). Instrument names are matched
first, longest match, and whole ("no acoustic guitar" leaves out that family, not the keys
part). Then come part words, then "or"/"and" before another named word. Words a negation used
are not read again. "rnb no drum beat" leaves out the drums and no longer raises.

**C22. Fixed** (5f3c9e0, 240323c). `TestC22TwoInstruments`. Each named family is resolved on
its own, under `asked <family> <role>`. A second family for a role already chosen gets its own
part, named after it. So "guitar and piano" plays both, and neither is reported "not
installed". Building Nylon Letter found that the bare key `asked Guitar` raised KeyError in
`genres.resolve`, which reads the part type from the key's last word. The unit stubs skipped
`resolve`. The follow-up test runs the real type lookup.

**C23. Fixed** (f9ca725). `TestC23OmittedRoles`. Left-out roles and layers are skipped before
their sounds are looked up. A brief without keys no longer needs an installed keys patch.

**C24. Fixed** (386b047). `TestC24DrumsOnly`. After the only/leave-out filter, sections that no
non-FX part plays are dropped, as long as one section remains. A drum beat starts on bar 1.
Breaks inside a section stay.

**C25. Fixed** (0e86f3d). `TestC25PopInKey` runs every emotion and seeds 1–4 against pop and
checks every rendered chord tone is in the scale. The silent `or bank` is gone. When none of
an emotion's progressions stay in the key, the genre's own in-key progressions in that mode are
used, else `I V vi IV` / `i VI III VII`. The brief says so ("none of dreamy's progressions stay
in C major ...").

**C26. Fixed** (fb0f0fd). `TestC26Inversions`. The bass degree is found by its interval (3rd
3/4, 5th 6/7/8, 7th 10/11, and 9 for a dim7), not by its place in the tuple. V11/5 gives G11/D,
V11/7 gives G11/F, and vii°7/7 gives Bdim7/G#. An absent degree is refused: I6/7, V11/3,
Isus4/3, Isus2/3, I/7. `midi.py` only lists intervals, and its slash bass is a plain note name,
so nothing changed there.

**C27. Fixed** (7e52f66). `TestC27GlideSpecs`. `validate` refuses `glides: true` unless every
bass part has `follow: kick` and all its sounds share one measured `BEND_RANGE` of 12+
semitones in one register. Your `["Mystery"]`, a Deep + Chrome mix (12 and 48) and 808 Bass (2)
are all refused. The three saved songs with glides still validate.

**C28. Fixed** (75ce529). `TestC28FxControls`. Notes and controller ramps come from one list,
`fx_points`: the transition points into the sections `play` names. `play: []` writes nothing,
and `transpose` moves the notes. A spec without `play` writes the same MIDI as before.

**C29. Fixed** (945f8a9). `TestC29EmptySpec`. `validate` refuses an empty progression (list,
empty or blank string), empty sections and empty parts. `build` validates first, so it stops
before making its folder.

**C30. Fixed** (6bc2882), in `tests/test_emotion.py::TestLoveSongKeys`. The test reads the
shipped rnb.yaml order. There, Soul Organ is fifth, so `_rotate` never reaches it: the old
positive control was truncation. A reduced library puts the organ among the first three. In
it, plain r&b reaches the organ and a love song never does. Checked: the test fails with the
avoidance turned off. "organ r&b" is tested separately and plays the organ.

**Live: One Twenty and Nylon Letter** (2026-12-17), your rank-3 test songs, in
`~/Music/Logic/One-Twenty/` and `~/Music/Logic/Nylon-Letter/`. Crash count stayed 0.
- **One Twenty**, "make a drums beat at 120 bpm": 120 BPM exactly (48 bars in 96.0 s), one
  track (Portland, Drummer), drums from 6 ms into bar 1, no empty section. Verified, and the
  mix check passes. It **fails the lift check**: the chorus rises 0.9 dB over the pre (the rule
  is 1 dB). In full songs the lift comes from the bass opening up and the chords doubling. Here
  the drums play alone, and the quiet sections' 0.8 velocity gives about −1.9 dB on this kit.
  Lowering that for drums alone would break the accent gap (your C5, H4). So it stays open, as
  a choice for the user.
- **Nylon Letter**, "heartfelt guitar r&b love song, no piano": 75 BPM, Bb major, 6 tracks,
  with Classical Acoustic Guitar on keys and no piano anywhere. The mix check passes. It is
  `incomplete`, not verified: Drummer's note 34 is no drum class the check judges (C10 working).
- The first One Twenty build found one more bug: `song build --close` closed with neither save
  nor discard, so C1 refused the project the bounce had left modified. The build now saves its
  own project before closing (9fe4984, `TestBuildClose`). The rebuild closed cleanly.

### Batch 4 (branch `auto/x1-replay`, 2026-12-19)

**C17. Fixed** (fad7f35). `TestC17PinnedPerformance` changes the cached groove between two renders
of one saved song. The build copies the performance into `song.yaml`, and one render reads one
take. A performance of another style or tempo, or with bad notes, is refused, and 120.0001 and
120.0002 BPM no longer share a recording. All 36 saved songs rendered byte-identical MIDI before
and after.

**C18. Fixed** (fad7f35). Writes to `sound_shifts.json` are a locked read-modify-write through a
private temp file. A damaged entry is reported and measured again instead of stopping the brief.

**Live: Recall Lane** (2026-12-19), your rank-4 test song, at 150 BPM. After the first build the
Trap style was recorded again (the new recording differs) and the cache file moved away. Recall Lane 2 was
built from the first song's `song.yaml`: both `.mid` files are
`3207a4c1aec98cc1ddda34e5e6efdce3219f5408a45c8922dc177119e9e06926`. All 8 parts pass in both and
the mix check passes. Both are `incomplete`, not verified: no class judges Trap Heat's pads 47
("Stomps") and 55 ("FX"). Not tested here: every bend's arrival against the patch, as your
Recall Lane row asks; the ranges come from the 2026-12-16 probes.

**One Twenty's lift, left open in batch 3, is closed.** Open off-beat hats and a crash every 4 bars
(9be91c1) were not enough: One Twenty 2 rose 0.95 and 0.91 dB, because the kick sets the level.
With one more kick a bar (b6a1f52), One Twenty 3 rises 1.72 and 1.63 dB. The 1 dB rule is
unchanged. Crash count stayed 0 over all four builds.

## Re-check (Codex)

_Pending Claude’s response._

## Outcome (user)

_Reserved for disputed findings after two rounds._
