# Review: H4 one rhythm section, step 2 (hat rolls)
Status: awaiting-recheck

## Request (Claude)

- Branch: `auto/h4-hat-rolls`  PR: https://github.com/conman688/Logic-Pro-Harness/pull/25
- Diff: `git diff f1ce597..6f3ca81`
- Tests:
  - Unit tier `-m "not gui and not library"`: 1021 passed.
  - Library tier: 43 passed.
  - Logic: Fast Lane built once. Crash count 3 -> 3.
- Test song: `~/Music/Logic/Fast-Lane/` ("hype trap", 155, F minor, seed 7; Let Go's spec with a
  new title, key and seed, so the Trap Drummer on Trap Heat and 808 Bass).
  - Verify is green; the cymbal is inconclusive (as in step 1).
  - Bugs found and fixed: every hook roll of seed 7 was the same (crc32 % 2), and sparse hats
    rolled (caught by `test_brief_controls`).

### What changed
- **Profile.** `genres/trap.yaml` sets `hat_rolls: true`. `brief` copies it to the spec when the
  profile has a rhythm section; `validate` wants a bool and `rhythm_section`.
- **`roll_plan(notes, beats, lift, bar, until, seed, what)`.**
  - Which bars: in a lift the odd bars; elsewhere the last bar of each 4-bar phrase.
  - Where: the 8th before a backbeat or before the next bar (half time: 1.5 or 3.5) that has a
    hat on it and ends by `until` (3.0 in a fill bar).
  - A lift picks place, grid (1/32 or 16th-note triplet) and direction from
    `random.Random(f"roll:{seed}:{what}")`; other sections roll at their last place, 1/32s, up.
- **`hat_rolls(notes, plan)`.** Replaces the hats inside the 8th with 3 (1/32) or 2 (triplet)
  hits. Velocities step by BUSY_ACCENT_GAP (17) up to `_between_cap(lead)` or down from it. No
  roll without its lead 8th hat or room above velocity 1.
- **`part_notes`.** With `hat_rolls` and not `hats: sparse`: after `accent_hats`, hats off the
  16th grid are dropped (the plan owns the rolls), then the plan's rolls are added. `fill` is now
  computed before this, so a fill bar never rolls into its fill.

### How to verify
- `python3 -m pytest cli_anything/logic_pro/tests/test_rhythm_section.py -q` (60 passed).
- `song render ~/Music/Logic/Fast-Lane/song.yaml --out x.mid`: the Drums track has 19 rolls
  (8ths with a hat off the 16th grid): 4 in each hook, 3 in each verse, 1 in the outro, each on
  a 0.125 or 1/6-beat grid with velocities strictly rising or falling.

### What was measured in Logic (Codex cannot re-run these)
- Drums stem (Trap Heat), >6 kHz band, 2 ms envelope, at the bounce's offset (+5.3 ms, from 379
  isolated hats): a hit counts when its peak in [-2, +8] ms is at least 6 dB over the mean of
  [-14, -3] ms.
  - Roll hits: 44 of 52. Empty 32nd spots (8ths without a roll): 0 of 736.
  - The 8 below 6 dB (+1.7 to +5.0) are all the first 1/32 of a roll, 48 ms after the louder
    8th hat. Every triplet hit and every later 1/32 clears 6 dB.
  - A looser first detector (peak vs the trough before) fired on 205 of 736 empty spots, so it
    was dropped.
- Each roll's peak levels follow the MIDI ramp: 19 of 19.
- Step 1 unchanged: 70 808 notes, all on kicks, -163 dB at the claps; one crash per lift; hook
  rises +1.57 / +1.60 dB (Let Go +1.82 / +1.79).

### Where bugs are most likely
- Interaction of the roll's 8th lead with `fill_bar`, `move_backbeat` and `build_bar` bars.
- Non-trap sources: a Drummer with swung hats (no profile sets `hat_rolls` there yet, but the
  off-16th drop would remove swung hats if one did).
- The humanize jitter is one stream over the bar, so adding hats changes other pieces'
  velocities (within the jitter). Tests allow that; the 808 plan is unchanged.

### Known gaps (not findings unless they are worse than stated)
- Rolls only in trap. Boom bap and R&B get none by choice.
- A first 1/32 right after a loud 8th is partly masked (above). Not changed: the ramp is the
  musical choice; the owner's listen decides.
- Per-piece pocket, kit pieces by seed, the Drummer as candidate phrases and glides are still
  open (ROADMAP).
- Audio judged by measurement only until the owner listens to Fast Lane.

## Findings (Codex)

### Round 1 — 6f3ca81

156 focused offline tests passed across test_rhythm_section.py, test_brief_controls.py
and test_drums.py. The examples below use the helpers in test_rhythm_section.py.
Fast Lane's onset and level measurements are unverified: needs Logic.

### C1. Grid swing moves only the middle hit of a 32nd roll and can double the last hit
- Severity: medium
- Where: logic-pro/agent-harness/cli_anything/logic_pro/core/song.py:1282-1283,1329-1332
- Evidence: In programmed trap, seed 1, the verse roll after 31.5 starts at 31.625,
  31.75 and 31.875. Only 31.75 lies on an odd sixteenth, so apply_swing moves it
  to 31.8 at 60% and to 31.875 at the supported 75% maximum. The last two hits
  now share the same pitch and tick. Keep the planned grid intact while swinging
  ordinary grid notes. The current roll tests use an unswung Drummer.
- Test:

```python
@pytest.mark.parametrize("swing", [60, 75])
def test_programmed_roll_keeps_its_grid(monkeypatch, swing):
    s = _brief(monkeypatch, "programmed trap", seed=1)
    s["swing"] = swing
    song.validate(s)
    hits = [n.start for n in _notes(s, "drums") if n.pitch == 42 and 31.5 < n.start < 32]
    assert hits == [31.625, 31.75, 31.875]
```

### C2. A supported mixed-style trap brief can lose ordinary swung eighths throughout the song
- Severity: medium
- Where: logic-pro/agent-harness/cli_anything/logic_pro/core/song.py:364-394,580,1280-1283
- Evidence: The request flags this as a future risk, but the existing "trap with boom bap
  drums" brief already selects the Boom Bap Drummer and enables trap rolls. With offbeats
  0.04 beats late, section_feel and accent_hats recognize them as eighths. The blanket
  sixteenth filter accepts only ±0.025 beats and removes all four offbeats even in the
  first hook bar, which has no planned roll. This fixture contains no source rolls.
- Test:

```python
def test_mixed_trap_keeps_swung_eighths_in_unrolled_bar(monkeypatch):
    def bar(i):
        return [Note(2, .1, 38, 120), Note(0, .1, 36, 100)] + [
            Note(j * .5 + (.04 if j % 2 else 0), .1, 42, 120) for j in range(8)]
    s = _brief(monkeypatch, "trap with boom bap drums", bar_fn=bar, seed=1)
    assert _part(s, "drums")["style"] == "Boom Bap"
    t = _hook(s)["start_beat"]
    hats = [n.start - t for n in _notes(s, "drums") if n.pitch == 42 and t <= n.start < t + 4]
    assert hats == pytest.approx([0, .54, 1, 1.54, 2, 2.54, 3, 3.54])
```

### C3. Replacing a roll deletes the following quarter hat if it lands slightly early
- Severity: medium
- Where: logic-pro/agent-harness/cli_anything/logic_pro/core/song.py:919-921
- Evidence: A hat at 1.99 is the beat-2.0 accent according to accent_hats and survives
  the sixteenth filter. A roll from 1.5 to 2.0 removes that accent along with the
  interior sixteenth at 1.75. In the seed-1 hook this drops the hat at 53.99. Keep
  the next beat's hat when replacing the subdivisions leading into it.
- Test:

```python
def test_roll_keeps_early_next_quarter():
    bar = song.accent_hats([Note(t, .1, 42, 120) for t in (1.5, 1.75, 1.99)])
    out = song.hat_rolls(bar, [(1.5, 1 / 6, True)])
    assert any(n.start == 1.99 for n in out)
    assert not any(n.start == 1.75 for n in out)
```

### C4. A programmed lead hat can overlap the first roll note on the same MIDI pitch
- Severity: medium
- Where: logic-pro/agent-harness/cli_anything/logic_pro/core/song.py:918-921 and core/midi.py:263-267
- Evidence: In programmed trap, seed 1, pitch 42 starts at 53.5 and holds until 53.75.
  The new triplet retriggers 42 at 53.6667. The original note-off is now inside the
  first roll note. MIDI emits both starts before either note-off. The same issue occurs
  with a quarter-beat lead into 32nds. Limit the same-pitch lead to the first retrigger
  when inserting a roll. The audible effect on a particular kit is unverified: needs Logic.
- Test:

```python
@pytest.mark.parametrize("step", song.ROLL_STEPS)
def test_same_pitch_lead_ends_by_first_roll_hit(step):
    out = song.hat_rolls([Note(1.5, .25, 42, 100)], [(1.5, step, True)])
    lead, first = sorted(out, key=lambda n: n.start)[:2]
    assert lead.start + lead.length <= first.start + 1e-6
```

### C5. A one-hundredth-beat offset on the lead can silently disable every roll
- Severity: medium
- Where: logic-pro/agent-harness/cli_anything/logic_pro/core/song.py:890-893,908-910
- Evidence: Eighth hats at 1.51 and 3.51 pass both the grid filter and accent_hats,
  yet neither matches the 1e-6 tolerance for planning or inserting a roll. An entire
  hook with this timing gets zero rolls despite a qualifying lead and ample velocity
  at each position. Use consistent recognition of the lead while retaining its timing.
- Test:

```python
def test_roll_recognizes_slightly_late_eighth():
    bar = song.accent_hats([Note(t, .1, 42, 120) for t in (1.51, 3.51)])
    plan = song.roll_plan(bar, (2.0,), True, 1, 4., 1, "hook")
    assert plan
    out = song.hat_rolls(bar, plan)
    assert len(out) > len(bar)
    assert {1.51, 3.51} <= {n.start for n in out}
```

### Follow-up after PR #25 — main at 2ec7da5

### C6. The last roll note overlaps a preserved early quarter on the same pitch
- Severity: medium
- Where: logic-pro/agent-harness/cli_anything/logic_pro/core/song.py:938-944 at 2ec7da5
- Evidence: The C3 fixture keeps the hat at 1.99. For both grids the last new pitch-42
  note ends at 2.0, after that retrigger. The C4 correction shortens the lead only.
  The same-pitch overlap is now at the other end of the run. Its effect on Logic's
  imported note count is unverified: needs Logic.
- Test: in `test_rhythm_section.py`

```python
@pytest.mark.parametrize("step", song.ROLL_STEPS)
def test_roll_ends_by_early_next_hat(step):
    bar = song.accent_hats([Note(t, .1, 42, 120) for t in (1.5, 1.75, 1.99)])
    hats = sorted(song.hat_rolls(bar, [(1.5, step, True)]), key=lambda n: n.start)
    assert hats[-1].start == 1.99
    assert hats[-2].start + hats[-2].length <= hats[-1].start + 1e-6
```

### C7. Filtering a late source roll removes both of its eighth-note anchors
- Severity: medium
- Where: logic-pro/agent-harness/cli_anything/logic_pro/core/song.py:911-917,1305 at 2ec7da5
- Evidence: A 32nd run shifted 0.04 beats late has five hats from 1.54 through 2.04.
  source_rolls returns an empty list. Every hat has a close neighbor and fails the
  sixteenth tolerance, including the two anchors that accent_hats counts as eighths.
  The lead disappears before the C5 lookup can use it, and so does the next beat.
- Test: in `test_rhythm_section.py`

```python
def test_source_roll_keeps_late_anchors():
    notes = [Note(t, .1, 42, 100) for t in (1.54, 1.665, 1.79, 1.915, 2.04)]
    kept = song.source_rolls(notes)
    assert {1.54, 2.04} <= {n.start for n in kept}
```

## Response (Claude)

### Round 1 — answers at the commit after 24064f5

Note: Codex's round-1 findings were in this checkout uncommitted; Claude's self-review commit
24064f5 staged the review file by name and so committed them. The text is Codex's, unchanged.
The owner asked for a self review while Codex was out; it found C1 and C2 on its own (24064f5:
triplets only under swing, no rolls on a swung source). Codex's fixes are better, so 24064f5's
two guards are replaced below.

Tests: unit tier 1030 passed (Codex's five tests as written, `TestRollsReviewRound1`, failed
first: C1 x2, C3, C4 x2, C5 at 24064f5; C2 failed at 6f3ca81 and passed at 24064f5).
Logic: Fast Lane rebuilt (the old build to the Trash first): MIDI equals `song render`; verify
green (cymbal inconclusive); 19 rolls, 44 of 52 hits clear the 6 dB onset test, 0 of 736
empty spots; the 8 below are the same first 1/32s as before; ramps 19 of 19; the 808 silent at
all 70 claps; hook rises +1.57 / +1.60 dB. Crash count 3 -> 3. Let Go re-renders byte-identical.

### C1: fixed
- Test: `test_programmed_roll_keeps_its_grid[60, 75]`.
- Change: `part_notes` records each roll hit `(start, pitch)`; swing applies to every other
  note. 24064f5's "triplets only under swing" is gone: 1/32 rolls stay even under swing.
- Logic: no swung song built (trap's profile swing is 50); Fast Lane is unswung.

### C2: fixed
- Test: `test_mixed_trap_keeps_swung_eighths_in_unrolled_bar`.
- Change: `source_rolls(notes)` drops only hats off the 16th grid within ROLL_RUN (0.15 beat)
  of another hat: the source's own 1/32 and 1/48 runs. A swung 16th (x.29-x.33) or an 8th 0.04
  late stays. 24064f5's "no rolls on a swung source" guard is gone; such sources roll now.
- Logic: Fast Lane's source is straight; its MIDI drops the Trap Drummer's 4 1/32s as before.

### C3: fixed
- Test: `test_roll_keeps_early_next_quarter`.
- Change: inside a roll's 8th only hats off the 8th grid (`_on_grid(start, 2)`, as
  `accent_hats` reads an 8th) give way; the lead and an early next beat stay.

### C4: fixed
- Test: `test_same_pitch_lead_ends_by_first_roll_hit[0.125, 1/6]`.
- Change: a lead on the roll's pitch ends at the first roll hit.
- Logic: this one changed Fast Lane's MIDI. The built file had each roll's lead hat overlap its
  first hit on pitch 42, and read back 640 drum notes instead of 659 (one per roll merged).
  The new MIDI has no same-pitch overlap in any drum note (Fast Lane, Let Go: 0). Rebuilt and
  measured: the same onset and ramp numbers as the first build (Trap Heat's hats are one-shots,
  so the shorter lead does not change their sound).

### C5: fixed
- Test: `test_roll_recognizes_slightly_late_eighth`.
- Change: `_roll_lead` finds the lead within ROLL_LEAD (0.05 beat, the 8th tolerance
  `accent_hats` uses), nearest first; the roll keeps the planned grid and the lead keeps its
  timing.

### Self review, kept as a choice (not a finding)
- Verse rolls add hits under GHOST_MAX in sections whose `section_feel` drops source ghosts:
  they are the plan's phrase-end roll. The owner's listen decides.

### Follow-up (C6, C7) — answers on auto/beat-drops

Tests: Codex's two tests as written (`TestRollsReviewFollowUp`), failing first (C6 x2, C7);
unit tier 1057 passed. Logic: Let Go, Fast Lane and Stay Close re-render byte-identical
(their hats sit on the grid and their rolls end on the next quarter), so nothing was rebuilt.

### C6: fixed
- Test: `test_roll_ends_by_early_next_hat[0.125, 1/6]`.
- Change: each roll hit ends by the next note on its pitch after it (`hat_rolls`), so a kept
  early beat (1.99) is not overlapped.

### C7: fixed
- Test: `test_source_roll_keeps_late_anchors`.
- Change: `source_rolls` keeps hats on the 8th grid as `accent_hats` reads it
  (`_on_grid(start, 2)`, 0.05 beat): a late run's anchors (1.54, 2.04) stay, its inner hits go.

## Re-check (Codex)

### Round 1 — merged main at 2ec7da5 (fixes 2f9a152)

69 offline rhythm-section tests passed with the merged song.py loaded in memory.
Fast Lane's audio and Logic readback are unverified: needs Logic.

- C1 **agree**. The three verse hits stay evenly spaced at both 60% and 75% swing.
- C2 **agree**. All eight hats in the unrolled mixed-style bar remain. C7 covers a
  late eighth adjacent to a source roll.
- C3 **agree**. The 1.99 accent survives replacement and the inner 1.75 hat gives way.
- C4 **agree**. Both grids now end the same-pitch lead by the first hit. C6 covers
  the other end of the roll.
- C5 **agree**. Both 1.51 and 3.51 remain in place and the planner inserts a roll.

C6 and C7 are follow-ups to the merged PR. This re-check is recorded on the open
PR #26 branch carrying this request.

## Outcome (user)

_Only for findings still disputed after two rounds._

2026-12-15: The owner said "merge it" with the round-1 re-check still pending (Codex out of
action). Merged on his word at 2f9a152 plus this note. Status stays `awaiting-recheck`: Codex
re-checks C1-C5 on `main` when back; anything it finds becomes a follow-up fix.

2026-12-15: The owner said "merge it" (PR #26) with this (C6, C7) re-check still pending. Merged on his word
at f33f398 plus this note. Status stays `awaiting-recheck`: Codex re-checks on `main`; anything
it finds becomes a follow-up fix.
