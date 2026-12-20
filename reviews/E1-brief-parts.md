# Review: E1 brief words choose the parts; no genre needed
Status: resolved

## Request (Claude)

- Branch: `auto/brief-parts`  Diff: `git diff 6e22e28..f3bedb7`
- Tests: unit tier -> 1107 passed. Brief only; no GUI code changed.
- Test songs: `~/Music/Logic/No-Drums/`, `~/Music/Logic/Drum-Beat-120/` (verify green)

### What changed
- `song._part_words`, `PART_WORDS`, `LEAVE_OUT_WORDS`, `ONLY_WORDS`: "no X" / "without X"
  leave parts out; "drum beat", "just drums", "drums only" keep the drums alone.
- `parse_brief`: no genre named takes the first of `DEFAULT_GENRES` holding the tempo.
- Without drums, `rhythm_section` (and so follow, hat rolls, glides) is not set.

## Findings (Codex)

Reviewed by Claude (2026-12-16): Codex is out of usage, and the owner said "Review them yourself".
- **C1** After main's 808 glides were merged in, the glides block looked for the bass part
  with `next(...)`, so "trap drum beat" and "trap, no bass" stopped with StopIteration.
- Checked, no finding: "a beat" alone keeps the whole song; "no" before a non-part word is left
  for the "not followed" warning; a brief that leaves nothing raises.

## Response (Claude)

- **C1 fixed**: glides only when there is a bass part. Failing tests first:
  `test_drums_alone[trap drum beat]` and `test_a_trap_song_without_bass_has_no_glides`.
  Unit tier 1107 passed.

## Re-check (Codex)

- C1: checked the fix and its tests; agree.

## Outcome (user)

_Only for findings still disputed after two rounds._
