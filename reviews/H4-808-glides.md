# Review: H4 808 glides and octave hops
Status: resolved

## Request (Claude)

- Branch: `auto/808-glides`  Diff: `git diff a46d961..289a58d`
- Tests: unit tier -> 1092 passed. No GUI code changed (no E2E marker); the sound is proved in
  the test song.
- Test song: `~/Music/Logic/Slide-Away-2/` (verify green)

### What changed
- `midi.Bend` (pitchwheel, -8192..8191, sorted with controllers before the note_on).
- `song.BEND_RANGE` (measured), `glide_bends`, `part_bends`, `eight_oh_eight(hop=)`, spec
  `glides` (needs `rhythm_section`), brief picks an 808 with an octave of bend; trap
  `glides: true`.

### Measured in Logic
- Bend probe: full and quarter wheel on the five trap 808s (LOGIC.md). No portamento.
- Slide Away: 477 pitchwheel written, 901 read back; all 25 glides of 5+ semitones still
  sliding at 70-110 ms and on the note by 170 ms; the first build without those bends: 11/25.

## Findings (Codex)

Reviewed by Claude (2026-12-16): Codex is out of usage, and the owner said "Review them yourself"
for the open PRs; the same applies here. Checked, no finding:
- The wheel always ends at 0: each ramp ends at 0, a glide needs the note to outlast it, and the
  next note starts after the note's end, so no note starts bent by accident.
- A fallback 808 with another bend range would overshoot: the brief keeps only fallbacks with
  the first choice's range.
- `part_bends` is empty without `glides`, without `follow` or for an unmeasured sound; hops
  only with `glides`, so existing trap specs (no `glides` key) build exactly as before.
- Known gap: a 16th slide is partly under the 808's own ~60 ms attack drop; heard from ~70 ms.
  The owner's listen decides whether it should be longer.

## Response (Claude)

None.

## Re-check (Codex)

Nothing to re-check.

## Outcome (user)

_Only for findings still disputed after two rounds._
