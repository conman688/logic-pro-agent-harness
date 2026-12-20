# Review: E1 instrument words; more varied sounds and layers
Status: resolved

## Request (Claude)

- Branch: `auto/instrument-words`  Diff: `git diff 07a2cea..54fb775`
- Tests: unit tier -> 1121 passed. Brief and profiles only; no GUI code changed.
- Test songs: `~/Music/Logic/Guitar-Love/`, `~/Music/Logic/Piano-Cypher/` (verify green)

### What changed
- `INSTRUMENT_WORDS` / `INSTRUMENT_SOUNDS` / `INSTRUMENT_ROLE`, `_instrument_words`,
  `_asked_part`; the families' sounds are resolved with the profile (`asked <role>` parts;
  `genres._resolve_part` takes the role's types).
- Chords: the seed picks, then fallbacks in its register. `LAYER_SETS` by seed.
- R&B, trap, boom-bap, pop profiles: guitars and new motif sounds.
- `_part_words` also returns families to avoid ("no guitar").

### Measured in Logic
- 14 sounds probed (LOGIC.md); Delicate Bells left out.

## Findings (Codex)

Reviewed by Claude (2026-12-16): Codex is out of usage, and the owner said "Review them yourself".
- **C1** "no strings" / "without guitar": the instrument word matched with the "no" left
  behind, so it added the very sound the brief ruled out.
- Checked, no finding: the asked sound's fallbacks share its register; romantic's avoid_sounds
  does not override an explicit "organ"; seed 1 keeps all three layers, so seed-1 briefs
  keep their parts; existing chord lists with one register pick as before.
- Known: the rotation changes which first sound some seeds get in the widened profiles (new
  briefs only; song.yaml keeps every built song).

## Response (Claude)

- **C1 fixed**: a negated instrument word is consumed and its family kept off every part.
  Failing tests first: `TestNegated` (2). Unit tier 1121 passed.

## Re-check (Codex)

- C1: checked the fix and its tests; agree.

## Outcome (user)

_Only for findings still disputed after two rounds._
