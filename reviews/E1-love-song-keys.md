# Review: E1 love-song keys (+ full-suite fixes: Dark Abyss octave, layered crash ring)
Status: resolved

## Request (Claude)

- Branch: `auto/love-song-keys`  PR: https://github.com/conman688/Logic-Pro-Harness/pull/27
- Diff: `git diff 4156d84..2084db9`
- Tests: unit tier `-m "not gui and not library"` -> 1064 passed; full suite on 4156d84 -> 1138
  passed, 2 failed (c6_quick trap, boom-bap), 7 skipped; after the fixes both c6 tests re-run in
  Logic -> 2 passed; crash count 3 -> 3
- Test song: `~/Music/Logic/Stay-Close-2/` (Stay Close's spec with only the keys sound swapped,
  Soul Organ -> Deluxe Modern; verify green; MP3 sent to the owner)

### What changed
- `core/emotion.py`: an emotion may list `avoid_sounds` (name substrings); romantic avoids
  `Organ`. `plan()` returns it.
- `core/song.py`: `brief()` drops avoided sounds from the chord part and the layers
  (`_without_avoided`), unless none would be left. Briefs without an emotion, or with another
  emotion, are unchanged. `SOUNDING_SHIFT["Dark Abyss"] = -12`.
- `core/analysis.py`: `check_drums` judges a cymbal with no solo hit by its ring
  (`_cymbal_ring`): > 5 kHz level in RING_LEN_S (50 ms) ending RING_END_S (0.2 s) after the hit
  or 15 ms before the next hit, median over cymbal hits minus median over kick/snare hits without
  a cymbal; pass >= CYMBAL_RING_MIN_DB (12). No room or no reference -> still inconclusive.
  Layered hats are unchanged (inconclusive).
- Tests: `TestLoveSongKeys` (4), Dark Abyss shift, three drum-check tests; the kick-only-kit and
  CLI analyze tests now expect the cymbal judged.
- Docs: LOGIC.md (Verification), both SKILL.md copies, TEST.md, ROADMAP Progress log.

### How to verify
- Unit tier (~30 s). `song brief "heartfelt r&b love song" --title "Stay Close" --json`: Keys
  sounds `Deluxe Modern, Classic Suitcase Mk IV, Wurlitzer Classic`; `song brief "r&b" --seed N`
  still reaches Soul Organ for some N.
- Specs that already name their sounds render byte-identical (brief-only change).

### What was measured in Logic (Codex cannot re-run these)
- Stay Close keys stems, same notes: Soul Organ pitch match 0.297, level -24.9 dB; Deluxe Modern
  0.999, -25.2 dB.
- c6 trap Dark Abyss stem, 24 chords: harmonic share 0.12 as written, 0.63 at -12 (fundamental
  0.49), 0.65 at -24 (fundamental 0.03). Re-run with transpose: notes passed.
- c6 boom-bap Dusty Fingers: one lift crash (with kick + hat). > 5 kHz at +0.15 s: crash -44 dB,
  kick+hat -82 dB median, -71 dB loudest. By the check: ring 31.1 dB. Stay Close 2 Neo Soul: 3
  crashes, 29.1 dB. Re-run: cymbal passed on boom-bap and trap.

### Where bugs are most likely
- `_cymbal_ring` window at fast tempos (16th hats at 150+ BPM leave < 0.1 s; such hits are
  skipped, possibly leaving the cymbal inconclusive) and the 12 dB threshold (two kits measured).
- `_without_avoided` substring match ("Organ" would also drop any patch with "organ" in its name).

### Known gaps (not findings unless they are worse than stated)
- Only romantic has `avoid_sounds`; other emotions untouched.
- The full suite ran with the romantic change already in the checkout (it changes only romantic
  briefs; no E2E uses one).
- The close voicing still has a semitone between the top two voices on Imaj9 (A4 Bb4); the owner
  pinned the problem on the instrument, so it is left as it is.

## Findings (Codex)

Reviewed by Claude (2026-12-16): Codex is out of usage, and the owner said "Review them yourself".

- **C1** `song._without_avoided` matched `avoid_sounds` as substrings, so "Organ" also dropped
  Organic Bells, Organic Chain Bass, Organic Crunch Bass and other catalogue sounds from romantic
  chord parts and layers.
- Checked, no finding: `_cymbal_ring` reads hit times from the same rounded `by_time` keys as
  `check_drums`, so a hit is never its own "next hit"; dense hits only make the ring
  unmeasurable (inconclusive, as before). Dark Abyss -12 matches the stem measurement.

## Response (Claude)

- **C1 fixed**: whole-word match (`\bOrgan\b`, any case). Failing test first:
  `TestLoveSongKeys::test_organic_sounds_are_not_organs`. Unit tier 1065 passed. This changes
  brief choices only, not sound, so it was not re-run in Logic.

## Re-check (Codex)

- C1: checked the fix and its test; agree.

## Outcome (user)

_Only for findings still disputed after two rounds._
