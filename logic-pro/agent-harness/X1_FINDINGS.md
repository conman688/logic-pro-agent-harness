# X1 findings tracker (Codex adversarial review, 2026-12-16)

The full review, with the evidence and the regression test each finding asks for:
[`reviews/X1-adversarial-review.md`](../../reviews/X1-adversarial-review.md) (branch
`review/x1-adversarial`). This file tracks the fixes so none is forgotten. Each fix follows
the protocol: a failing test first, then the fix, then an answer in the review file.
**Deferred** needs the owner's OK.

Status: open, in progress (branch named), fixed (PR), unfounded (with evidence), deferred (OK'd).

## Part 1: findings, by fix batch

### Batch 1: safety (branch `auto/x1-safety`)

| # | Sev | Finding | Status |
|---|---|---|---|
| C1 | high | `project close` by default discards unsaved changes and can close the wrong project (a stale session path falls back to the first document) | fixed on `auto/x1-safety` |
| C2 | high | Reusing a `song build` output folder overwrites song.yaml, the MIDI and report.json before the build succeeds | fixed on `auto/x1-safety` |
| C3 | high | `render` writes through a pre-existing `x.mid.tmp`, and two writers share it | fixed on `auto/x1-safety` |
| C4 | high | `transport position` sends a raw key with no document open (hazard 16) | fixed on `auto/x1-safety` (live: refused with no document; read 1 1 1 1 with Missing Eight open, 2026-12-17) |
| C5 | high | Import Audio and Export All Tracks click menu items with `check_enabled=False` | fixed on `auto/x1-safety` (live: octave probe exported and closed, 2026-12-16) |
| C6 | high | A late Export panel can overlap the scratch-project close (hazards 14-15) | fixed on `auto/x1-safety` (live: octave probe exported and closed, 2026-12-16) |
| C7 | high | The octave probe and the patch fallback swallow ScreenLockedError, LogicAlertError and failed closes | fixed on `auto/x1-safety` |
| C8 | high | Mackie teardown can close while the LCD shows transient Pan text, and a timeout returns normally (hazard 19) | fixed on `auto/x1-safety` (live: Missing Eight, about 15 surface connections back to back, every readback fine, 2026-12-17) |
| C9 | high | Two sessions can own the same Mackie surface at once | fixed on `auto/x1-safety` (live: two `mix status` 1 s apart ran one after the other, both read 8 tracks, 2026-12-17) |
| C19 | high | Session locking loses another session's updates (stale snapshot written under the lock) | fixed on `auto/x1-safety` |

### Batch 2: verification that passes when it should not (branch `auto/x1-verification`)

| # | Sev | Finding | Status |
|---|---|---|---|
| C10 | high | A MIDI/stem track-count mismatch drops note checks, and "All parts verified" follows, even with `--strict`; a hat-only inconclusive result adds no failure | fixed on `auto/x1-verification`: `state` verified / incomplete / failed / audible only; unclassed drum notes are a check `other` |
| C11 | high | Truncated melodic and FX stems pass (onsets past the end of the file are ignored) | fixed on `auto/x1-verification`: notes past the end count as silent; > 10 % or 3 in a row fails |
| C12 | high | A sustained tone verifies four nonexistent kicks | fixed on `auto/x1-verification`: a kick needs a 3 dB rise at its hits |
| C13 | high | A hat alone certifies a missing crash, including the layered ring check | fixed on `auto/x1-verification`: solo means that piece alone; the ring reference holds every other note |
| C14 | high | The octave probe can cache noise or a wrong pitch as a measured shift | fixed on `auto/x1-verification`: evidence per chord, octave agreement for the probe, upward shifts |
| C15 | high | `--no-verify` builds report plain success, with no "not verified" label | fixed on `auto/x1-verification`: `verification: not verified`, printed by the CLI |
| C16 | high | Build success ignores a failed fader readback and drops bounce warnings | fixed on `auto/x1-verification`: `applied: false`, `problems`, bounce and loop warnings kept |
| C33 | high | A silent verse plus a single tone satisfies the section-energy mix check | fixed on `auto/x1-verification`: `mix_contribution`, the bounce against the weighted stems; after Missing Eight also per bar and per stem against its fader |

### Batch 3: brief and song bugs (branch `auto/x1-briefs`)

Live (2026-12-17): One Twenty (120 BPM drum beat) is verified, starts on bar 1 and lasts 96.0 s
for 48 bars, but fails the lift check (chorus +0.9 dB; fixed in batch 4). Nylon
Letter (guitar R&B, no piano) is ok and `incomplete` (Drummer note 34). Seen while building:
`song build --close` refused its own modified project; the build now saves before closing.

| # | Sev | Finding | Status |
|---|---|---|---|
| C20 | med | "808" blocks the tempo match ("... 808 glides at 150 bpm" gives 145), and glides are reported as "not followed" | fixed on `auto/x1-briefs`: every number is a tempo candidate, bpm wins; glides/808 followed or explained |
| C21 | med | Negation misses multi-word instruments ("no acoustic guitar"); "rnb no drum beat" raises; "no pads, guitar" loses the guitar | fixed on `auto/x1-briefs`: words keep their comma; instrument names matched first and whole in a 'no' list; used words skipped |
| C22 | med | Two instruments for keys ("guitar and piano") lose one and report it as not installed; "guitar r&b no piano" drops the guitar | fixed on `auto/x1-briefs`: each family resolved on its own (`asked <family> <role>`); a second instrument gets its own part |
| C23 | med | Left-out roles still require an installed sound (LookupError) | fixed on `auto/x1-briefs`: left-out roles and layers skipped before their sounds are looked up |
| C24 | med | A drums-only beat keeps the arrangement's empty intro and bridge (12 empty bars) | fixed on `auto/x1-briefs`: sections no part plays are dropped; breaks inside sections stay |
| C25 | med | Pop's diatonic filter silently restores the full bank when nothing fits | fixed on `auto/x1-briefs`: the genre's own in-key progressions, else a diatonic one, with a warning |
| C26 | med | Inversion indexing puts the 7th under a requested 5th (V11/5 gives G11/F) | fixed on `auto/x1-briefs`: the bass degree found by interval; absent degrees refused |
| C27 | med | Hand-edited glide specs validate with mixed bend ranges or unmeasured sounds | fixed on `auto/x1-briefs`: validate needs follow: kick and one measured bend range 12+ in one register |
| C28 | med | FX parts ignore validated `play` and `transpose` | fixed on `auto/x1-briefs`: `fx_points` filters by play for notes and ramps; transpose honoured |
| C29 | low | An empty progression validates, then divides by zero | fixed on `auto/x1-briefs`: validate refuses empty progression, sections, parts |
| C30 | low | The organ-availability test checks a palette order that no longer ships | fixed on `auto/x1-briefs`: shipped palette, a reduced library where the organ competes, explicit organ separate |

### Batch 4: replayability (branch `auto/x1-replay`)

Live (2026-12-19): Recall Lane (150 BPM trap, 8 parts) was built, its Trap performance recorded
again (the new recording differs) and that cache file moved away. Recall Lane 2, built from the first song's
`song.yaml`, has the same MIDI SHA-256 (`3207a4c1...`). All 8 parts pass in both; the state is
`incomplete` because no class judges Trap Heat's pads 47 and 55. One Twenty 3 settles the lift
left open in batch 3: its choruses rise 1.72 and 1.63 dB. Crash count stayed 0.

| # | Sev | Finding | Status |
|---|---|---|---|
| C17 | high | A changed Drummer cache changes the MIDI of an identical spec (the performance is not pinned) | fixed on `auto/x1-replay` (fad7f35): the build copies the performance into `song.yaml`; one of another style or tempo is refused |
| C18 | med | Concurrent `sound_shifts.json` writes lose entries; malformed entries stop briefs | fixed on `auto/x1-replay` (fad7f35): locked read-modify-write; damaged entries are reported and measured again |

### Batch 5: played feel (branch `auto/chord-feel`, not merged)

| # | Sev | Finding | Status |
|---|---|---|---|
| C31 | med | Played timing reintroduces overlapping notes on the same pitch (hats, motif) | open |
| C32 | med | Played timing moves hits into a protected beat-drop silence | open |

## Part 2: alignment backlog (Codex's ten next steps, in its order)

1. **Protect the take and the session** (C1-C9, C19). Test song: Safe Return.
2. **Evidence for every expected part** (C10-C15, C33). Test song: Missing Eight.
3. **Brief intent survives sound selection** (C20-C25). Test songs: One Twenty, Nylon Letter.
4. **Replayable performances** (C14, C17-C18, C27). Test song: Recall Lane.
5. **Articulation and pocket survive export** (C31-C32). Test songs: Loose Thread, Wire Roll.
6. **Write for a vocal phrase**: leave openings for the answer; zero unplanned motif/counter overlaps (the seed-1 hooks had 11 of 11). Test song: Answer Late.
7. **A purpose for each section occurrence**: the last hook as a payoff; vary the bridge harmony. Test song: Third Time.
8. **Kick, 808 and hats separated** by sound and timing; mono and phone translation; pitched rolls. Test song: Low Signal.
9. **A vocal-aware automated mix**: EQ, pan, sends, rides; integrated loudness and true peak checks. Test song: Near Water.
10. **A sample-led alternative** (Quick Sampler) and learning from blind choices. Test song: Paper Cut.

Logic capabilities Codex found missing (see its coverage table): automation lanes, Smart
Controls, Live Loops, Sampler and Quick Sampler, Alchemy, Flex Time and Flex Pitch, Stem
Splitter, Mastering Assistant, Arrangement track, tempo and key change maps, score, video and
Atmos.

## Calibration (batch 2)

The new verification rules were run offline on the 24 songs in `~/Music/Logic` that kept their
stems, MIDI and bounce (about 160 stems, 175 sections), before and after the change:

- Note checks: no new failure. Sounding notes identical to before (the upward search fires
  only when the written fundamental holds under 1 % of the octave above). The one failure,
  Agile Synth Bass in Hold On To Me, failed before too (it sounds under A0).
- Drums: every kick rises 3 dB or more; every lift crash finds a reference holding its other
  notes. Notes no class judges: note 34 in the Drummer kits (Motown Revisited, Neo Soul,
  Portland, SoCal) and 58 (Platinum Cuts snap), 47 and 55 (Trap Heat stomps, fx) are now
  listed as `other`, never heard alone, so those songs verify as `incomplete`, not failed.
- Mix check: an energy fit, because stems and bounce are separate renders and a free-running
  synth renders a new waveform each time (a sample-level fit left -1 to -3 dB residuals on
  half the songs). Worst band gap in any section: 3.9 dB (tolerance 6). Six stems under 1 % of
  the stems' energy got no weight: stems under 5 % are reported, not judged.

## Missing Eight (batches 1 and 2 live, 2026-12-17)

Trap, 141 BPM, Eb major, 64 bars, 8 tracks (`~/Music/Logic/Missing-Eight/`). Clean build:
`verification: verified`, 8 of 8 parts, `mix_contribution` passed (worst section 0.9 dB, each
stem's fit within 0.9 dB of fader + St Out). Crash count 0 throughout.

Planted omissions, checked against the same stems (scratchpad, not kept):

| Bounce | How | Before the fixes | After |
|---|---|---|---|
| repeat | second clean bounce | passed (1.2 dB) | passed |
| no 808 | Deep 808 Bass muted in Logic (41 % of the energy) | **passed** (fit -31 dB > -40 floor) | fails: 25 dB under its fader |
| no keys | Pop Producer Keys muted | failed on the intro only | fails: intro silent, keys 14 dB under |
| no counter | Bleepy Lead muted (2 %) | **passed, unreported** | not judged, reported as a warning |
| tail cut | bars 61-64 silenced (ffmpeg) | failed (outro -20.7 dB) | fails |
| verse gap | bars 45-52 silenced | **passed** (section 2.9 dB) | fails: bar 45, -14.3 dB |

Fixes (failing tests first, `tests/test_x1_verification.py`, `tests/test_mcu.py`):
- Every bar is judged for a band that falls short (`MIX_BAR_TOL_DB` 8); silent frames are left
  out of the fit, so a dropped bar is not blamed on other bars.
- Each stem is judged against its fader readback plus St Out (`song.set_level`,
  `MIX_GAIN_DROP_DB` 10); a stem too faint to judge becomes a build warning.
- `mix status` left the "Trap Heat" plug-in window open, and `project close` then refused (C6
  working as meant). A surface connection now closes the plug-in windows it opened.

Calibration after the fixes: the 26 songs with stems all still pass; stem fits -4.9..+5.1 dB
from their set level (149 stems); worst bar shortfall -6.6 dB (Fast Lane, bar 52).

## Seen while fixing

- 2026-12-17, Missing Eight build: the octave probe for Bleepy Lead hit "No track is selected in
  Logic" again (same timing as 2026-12-16); the build wrote it for the counter norm and warned.

- 2026-12-16, live octave probe (Studio Grand): the first run failed in `library.load_sound` with
  "No track is selected in Logic" (the Library pane read no current track just after the MIDI
  import); the retry passed. Pre-existing timing; the scratch project still closed cleanly.

