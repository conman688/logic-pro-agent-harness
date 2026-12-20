Continue building `cli-anything-logic-pro`, my CLI-Anything agent harness that drives the real
Apple Logic Pro on my Mac, in `~/logic-harness/logic-pro/agent-harness`.

Setup (as of 2026-12-12, end of the "D6 + emotion engine" chat):
- macOS 15.8.3, **Logic Pro 12.4** (Logic 13 needs macOS 26.1, so we stay on 12). The sound library
  lives on `/Volumes/External` (USB ExFAT; symlinked from `/Library/Application Support/Logic` and
  `GarageBand`). Keep the drive mounted.
- Python: `/usr/local/bin/python3` (python.org 3.14). The CLI is installed editable from the main
  checkout; put `/Library/Frameworks/Python.framework/Versions/3.14/bin` first on PATH (the default
  PATH finds the system Python 3.9, which lacks `click`). To test a worktree, set
  `PYTHONPATH=<worktree>/logic-pro/agent-harness` (it wins over the editable install). zsh does not
  word-split `$var`: use bash scripts or shell functions for loops over arguments.
- Backups of the 11.2.2 setup are verified zips in `/Volumes/External/Backups/pre-logic-12/`. Do not
  touch them.
- Git repo `~/logic-harness`, remote https://github.com/conman688/Logic-Pro-Harness
  (**private**, branch `main`, head `9d7d807` = PR #19). Ask me before every commit and push unless I
  say "commit and merge" (then: commit on an `auto/*` branch, push, PR, merge, pull `main`). Stage
  files by name, never a folder: `graphify-out/` is untracked and must stay out of commits
  (`git diff --cached --name-only | grep graphify` must be empty). The repo has no CI.
- graphify: query `graphify-out/` (`graphify query "..."`) before reading files; run
  `graphify update` after code edits.
- Crash reports: `ls ~/Library/Logs/DiagnosticReports | grep -c '^Logic Pro'` is **3**. Check it
  before and after every GUI step; after a crash run `launch` first.
- The harness home (`~/.cli-anything-logic-pro`, or `CLI_ANYTHING_LOGIC_PRO_HOME`) now also keeps
  `ax_paths.json` (the Tracks header AX path) and `fx_pages.json` (plug-in page maps). Both are
  checked on use and safe to delete (it only costs a search or a page walk).
- The Mackie Control surface is healthy: one "Mackie Control" on port "Logic Harness MCU". Check with
  `strings ~/Library/Preferences/com.apple.logic.pro.cs | grep -c "Mackie Control #2"` (0 = fine).
  **Hazard 19 happened again on 2026-12-12** after a trial that closed the port without waiting
  ~2 s for the strip names after Pan (reverted). Symptoms: 0 strips, empty insert list, digits "EQ",
  plug-ins read as one page; `main` fails the same way, so it is Logic's state, not the code. Fix
  (with my OK): quit Logic with no document open, copy
  `~/Documents/logic-harness-preserved/com.apple.logic.pro.cs.before-D0-2026-12-09` over
  `~/Library/Preferences/com.apple.logic.pro.cs` (back up the current one first), relaunch; Logic
  installs one unit on the next connection. Never close the surface during Logic's Pan text.

## Where things stand

Merged to `main` this chat:
- PR #17 **D6 transitions ✅**: fx parts into each lift (hook/chorus/drop) per genre `transitions:`;
  swell (Cymbal Swell), riser (Zippy Build-Up, CC11 0→127 + CC74 16→127), sweep (chord part, CC74
  0→`CC74_HOME`, 14 measured sounds). Verify: FX rise ≥ 6 dB, brightness ≥ 1.5×. MCU fader no longer
  learns a level Logic prints late; one retry with a cleared curve. Test song **Rise Line**
  (`~/Music/Logic/Rise-Line/`).
- PR #18 **title seeds** (done by a side session): with no `--seed`, `seed_for(title or brief)` picks
  key, progression, tempo, Drummer style, first bass and chord sound; `--seed 1` = genre defaults;
  `song build --title`; C6 E2E pins `--seed 1`.
- PR #19 **E1 emotion engine, harmony and voicing** (offline, **not yet heard in Logic**):
  `core/emotion.py` (11 emotions with aliases, mode, tempo place, voicing, 3-4 progressions each with a
  `why`; never the plain i VI III VII loop); `song brief "heartbroken r&b"` takes key, chords, tempo,
  voicing from it; `theory.voice_lead` voices every chord part (least motion, common tones, smooth
  top, close/open, 9ths drop the 5th, no 2nds under C4, no semitone rubs where avoidable); chord
  qualities 9, maj9, m9, 7sus4, madd9.
- Tests on `main`: unit tier **883 passed**. **The full suite has not run since PR #16**: D6 (c6_quick
  passed 3/3 before merge), seeds and E1 are untested together in real Logic.
- Uncommitted on `main`: two ROADMAP E3 edits (pedal hi-hats; kick families per genre) and this file.

My listen (2026-12-12), and what it means:
- **Slow Burn** (rnb, Eb major, neo-soul ii7 V7 Imaj7 IVmaj7, Classic Suitcase Mk IV, Drummer Neo
  Soul) is my favourite: "beautiful keys and chord selection", drums good. **Rise Line** and **Night
  Shift** awesome but near twins (fixed by title seeds). **Two Step Lights** least favourite: "very
  generic", no emotion (plain triad loop, stock house sounds, grid drums). Corner Store not heard yet.
- **Emotion is now the centrepiece**: songs must make listeners feel something. ROADMAP **Phase E**
  (E1 harmony/voicing 🟡, E2 sound character, E3 modern drums, E4 shape, E5 melody, E6 listening
  log) is the main track. Judge every feature by what I feel on a listen, not only by `verify`.
- Keep read-only, never rebuild: Shelf Life, Slow Burn, Rise Line, Night Shift.

## Next, in order

1. **E1 test songs** (needs the Mac, ~15 min): 3 songs, e.g. heartbroken, hopeful, dark, each with a
   `--title`. Send me the MP3s **without saying which emotion is which**; ask what each made me feel;
   log it (E6). Fix what I dislike.
2. **Full suite** (~47 min, tell me first; Mac needed).
3. **E3 modern drums** (I asked for this; research gist at the end of this item):
   - What I want: for pop, hip hop/rap and R&B, modern trap-style patterns with variation; a kick
     from the genre's family (trap/hip-hop kicks for trap and hip hop, electronic kicks for
     electronic, live-sounding kicks for rock and, when it fits, R&B), varied per song; snare/clap
     not the same every time; a good selection of closed hats, **pedal hats** ("808 pedals are good
     too"), open hats; crashes occasionally.
   - Material: catalogue `--type kit_piece` has 3,594 single pieces (436 kicks, 628 snares, 309
     claps, 569 hats, 298 cymbals, 10 pedal hats incl. "Hi-Hat Pedal - Tight Trap"/"- Platinum").
     All sit in Logic's Electronic Drums folder (weak genre tags): take the family from the parent
     kit ("Kick 1 - Trap Heat" → Trap Heat → trap) plus a measured sound check; live kicks come from
     the acoustic Drummer kits (no acoustic single pieces installed).
   - Plan: probe in Logic first (load one kit_piece patch on a track: which note plays it, load time);
     per-role drum tracks; 16th hats with 1/32 and triplet rolls and velocity ramps (grid already
     has `r` and `t` steps); clap on 2 and 4 (pop) or half-time 3 (trap/rap); open hat closing
     phrases; crash at a lift; "hip hop"/"rap" brief the modern sound (boom bap only by name; today
     they alias to boom-bap); pop and R&B default to it (a named Drummer style like "neo soul" still
     wins). Offline parts (piece pools, patterns, unit tests) can start without the Mac.
   - Research gist: 808 = bass and rhythm, short punchy kick layered on its attack; clap stacked on
     snare (+ snap); trap hats 16ths + 1/32/triplet rolls before the snare or loop end, velocity on
     every hit; drill hats syncopated with gaps; jerk stuttered rolls and double-time claps; rage fast
     hats, distorted drums; plugg sparse hats, muffled filtered claps, crashes, 808 rimshots.
4. **E2 sound character** (Mac: measure brightness/attack/sustain from stems; tag warm, dark,
   bright, intimate, huge; each emotion prefers its character).
5. E4 shape, E5 melody; then 1.7/D2 mastering, D9 delivery, the wow layer (D11 first).
6. **D17 public release** only when I ask (history rewrite needs my explicit OK).

Per milestone: probe Logic first and write what you measure into LOGIC.md; failing unit test first
(FakeLogic in `tests/test_mcu.py` models every measured surface behaviour), then a real-Logic E2E with
its own pytest marker (add it to `pytest.ini`); then the **milestone test song** (ROADMAP
Principles): a song made with harness commands only that uses as many features as possible, above all
the new one, saved in `~/Music/Logic/<Song Name>/` (`.logicx`, WAV + MP3 bounce, stems, `report.json`
of every command, result, feature and bug). Fix every bug it finds (failing unit test first, then
re-run the step in Logic) before the merge. Send me the MP3. Then update LOGIC.md, both SKILL.md
copies (`cli_anything/logic_pro/skills/SKILL.md` and `skills/cli-anything-logic-pro/SKILL.md`, kept
identical), both READMEs, TEST.md and the ROADMAP (row + Progress log).

**Never delete, trash, overwrite or rebuild `~/Music/Logic/Shelf-Life/`, `Slow-Burn/`, `Rise-Line/` or
`Night-Shift/`.** I love those songs. New songs go in new folders. Reading or copying a `song.yaml` is
fine.

Housekeeping (ask me first): three merged worktrees can go: `~/logic-harness-fixes`,
`-mix`, `-public` (`git worktree remove`), and the merged local `auto/*` and `d0-banks` branches
(now also `auto/d6-transitions`, `auto/e1-emotion`). The side session "Seed songs from their title"
is finished and can be archived.
D0's locked-screen check is still open (needs me to lock the Mac during a run).

Read, in this order:
1. `ROADMAP.md`: "Principles", **"Phase E: Emotion engine"**, "Suggested order", and the Progress
   log entries "2026-12-12: E1 emotion engine", "song seeds from the title", "D6 transitions".
2. `LOGIC.md` §4 (hazards, especially 1, 14-19), §6 (Mackie Control: banks, pan, sends, plug-ins,
   plug-in parameters, page map cache, answer times) and §7 (Speed).
3. `cli_anything/logic_pro/skills/SKILL.md` (agent-facing guide; emotion briefs and `--title`).
   Code for E3: `core/song.py` (`GROOVES`, `drum_source_bars`, `_drum_choice`, `brief`),
   `core/emotion.py`, `core/theory.py` (`voice_lead`), `genres/*.yaml`.
4. `cli_anything/logic_pro/tests/TEST.md` (tiers and markers).

Mackie Control facts that cost time to learn (details in LOGIC.md §6):
- A plug-in's parameter pages also read `P<n>` on the digits; reach the insert view from pan mode and
  check row 1 shows the strip names. On a parameter page Cursor Up/Down switch the channel's insert.
- A V-Pot push on an Aux strip can open the **selected track's** plug-in: `open_plugin` checks the
  channel view (`PL`) against the strip's inserts and opens the slot from there (Select if needed).
- Row 2 can trail the assignment digits after a slot step: keep the 0.3 s minimum.
- The surface opens a plug-in window while its pages show; one left open blocks `audio bounce` as an
  alert (`require_no_alert` now closes it).

Open, not blocking: bass patches Deep Groove Synth Bass, Agile Synth Bass, Cloud Bass unmeasured
for octave share; Dark Glide/Acid Etched ambiguous. Decisions waiting on me: repair the sound
library (1,711 missing Alchemy samples, 117 incomplete patches); move the library to APFS (the
internal disk is too small: 93 GB bundle, 54 GB free). I decided not to install the context-mode
plugin for now (2026-12-12).

Rules learned the hard way:
- **Token budget:** status updates only when needed (phase change, real finding, blocker,
  decision for me). No per-command narration or recaps; trim command output before it lands.
- Never open Logic menus over Accessibility (it crashed Logic); AX-press menu items directly.
  Never open context menus (hazard 17: invisible to AX, blocks AppleScript).
- **Hazard 16:** never send keystrokes to Logic with no document open. After any manual
  key-command or menu session, quit and relaunch Logic before a run.
- Never leave a Logic dialog open while documents change underneath it (hazards 14 and 15).
- Close and settle between projects; check `project list` before opening another. Save and close a
  milestone song before the full suite.
- Unit tests must never touch my real harness home: fixtures set `CLI_ANYTHING_LOGIC_PRO_HOME` to a
  temp folder.
- GUI work needs the Mac unlocked (`macos_bridge.screen_locked`). I am often away: if it is locked,
  do the offline parts and tell me what still needs the screen.
- Prove every part is audible (isolated, like-for-like measurement) before saying a song or kit
  works. Fader, pan, send and plug-in moves are proved in a mix `audio bounce`: stems are pre-fader
  and pre-pan. Logic kits 16 and 25 are kick-only.
- `timeout` does not exist on macOS; `--trace off` is a Playwright flag, not pytest's.
- Test tiers: while working, unit tests (`-m "not gui and not library"`, ~6 s) plus the markers
  `tests.pick` names; smoke (`-m smoke`, ~2.5 min) at the end of a milestone; the full suite
  (~45 min, takes over the mouse) after shared GUI-code changes, a Logic upgrade, or before a
  merge. Run long tests in the background and tell me before a long run. Use `--basetemp` in the
  scratchpad.
- Failing test before every fix. Failures: root cause first; every attempt a different hypothesis;
  ~45 minutes per problem, then park it and come back later.
- Move my files to the Trash rather than deleting them. Keep E2E temp and probe projects out of
  `~/Music/Logic` (only milestone test songs go there).
- No purchases, sign-ins, system-setting changes or macOS/Logic updates without asking me. That
  includes Logic's preference files (the hazard 19 fix needs my OK).
