# Review: X2, X3 score correctness (key mode, kit roles)
Status: resolved

Self-review by Claude on 2026-12-19: Codex was out of usage and the owner gave merge authority for this
run. Codex has not seen this diff; its findings are welcome after the merge.

## Request (Claude)

- Branch: `auto/score-correctness`
- Diff: `git diff 5325990..auto/score-correctness`
- Tests: unit tier -> 1378 passed; Logic: three builds, crash count 0 -> 0
- Test song: `~/Music/Logic/Open-Window/` (6 of 6 parts pass, state `incomplete`: no class judges
  note 58), and `~/Music/Logic/Second-Kick/`

### What changed
- A key without a mode is major in the motif as in the chords; `song render` and `song build` warn.
- `song.Kit` / `kit_roles`: kick, snare and hat pads by the kit's pad names, else General MIDI.
- `pin_performances` also keeps the pad names in `song.yaml` (`pads`).
- `pad_conflicts`: a fallback kit that plays a used pad in another role is named.

### Known gaps
- The lift crash (49) and added open hats (46) are written on General MIDI pads, which some kits
  use for something else.
- Roles come from the first sound in the list. A fallback warns; it does not plan the part again.

## Findings (self-review)

**S1.** A bass on the kicks of a kit with no kick would be silent with no word about it. Fixed: a
warning, `test_a_kit_that_plays_no_kick_leaves_a_warning_not_a_silent_bass`.

**S2.** The kit's roles were read from the catalogue once per drum note. Fixed: read once per part.

**S3.** The extra chorus kick from batch 4 read General MIDI kicks. Fixed at the merge: it uses the
kit's roles.
