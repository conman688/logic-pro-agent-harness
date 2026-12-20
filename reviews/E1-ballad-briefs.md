# Review: E1 ballad briefs (pop love ballad test song)
Status: resolved

## Request (Claude)

- Branch: `auto/pop-love-ballad`  PR: https://github.com/conman688/Logic-Pro-Harness/pull/28
  (stacked on PR #27, base `auto/love-song-keys`)
- Diff: `git diff 41b0805..b357fdc`
- Tests: unit tier `-m "not gui and not library"` -> 1071 passed after the listen fixes (commit
  after e41c216); no GUI code changed (brief
  only); crash count 3 -> 3
- Test song: `~/Music/Logic/Hold-On-To-Me/` (verify green, no inconclusive; MP3 sent)

### What changed
- `core/song.py`: BALLAD_WORDS ("ballad", "ballads"), BALLAD_TEMPO 72, BALLAD_TEMPOS (seed pick,
  seed 1 = 72). `brief()` removes the word, uses the ballad tempo unless the brief names one
  (before the emotion's tempo), and sets `breaks: true`.
- `TestBallad` (3), SKILL.md (both), TEST.md, ROADMAP.

### Listen fixes (10c1d56)
- `SOUNDING_SHIFT["Agile Synth Bass"] = -24` (measured: 0.95 at -24, 0.33 as written).
- `theory.voice_lead`: no three adjacent voices within a major 3rd (`CLUSTER`) when avoidable;
  `close` may stretch to 14 semitones only to escape one. **This changes chord MIDI for every
  genre's new renders** (existing song folders are not rebuilt).
- `theory.scale_pcs`; `emotion.plan` keeps only in-key progressions for `diatonic: true`
  profiles (pop). Test song Hold On To Me 2 (`~/Music/Logic/Hold-On-To-Me-2/`), verify green.

### How to verify
- `song brief "heartfelt pop love ballad" --title "Hold On To Me"`: tempo 74, breaks true, a
  tempo-range warning (pop 95-128), "heartfelt" still not followed.
- `song brief "pop love song" --seed 1`: unchanged (110 BPM, no breaks).

### What was measured in Logic (Codex cannot re-run these)
- Verify: all parts passed; chorus rises +5.96 / +4.62 / +2.39 dB; bounce peak -7.7 dBFS.
- Drop in bar 16: snare build on beats 1-2.5, then drums -89 to -143 dB from beat 3 (1/16
  windows); bass not playing in the pre. Agile Synth Bass passed at the written octave.

### Where bugs are most likely
- The ballad tempo bypasses the emotion's tempo place and the genre range (by design; warned).
- `breaks` on a genre whose arrangement was not designed for it (pop: drop before chorus 1;
  the drumless bridge counts as the second drop).

### Known gaps (not findings unless they are worse than stated)
- "heartfelt" has no control; no ballad keys rhythm (arpeggios), dynamics or space yet.

## Findings (Codex)

Reviewed by Claude (2026-12-16): Codex is out of usage, and the owner said "Review them yourself".

No findings. Checked:
- `scale_pcs`: `key_spelling` always returns major or minor (`parse_key` knows no other modes),
  so `SCALE_STEPS[mode]` cannot miss.
- Pop `diatonic`: it filters every pop emotion's bank, not only romantic, so a pop brief can
  get a different progression for the same seed than before. That is intended: song.yaml
  records the chords, so existing songs rebuild unchanged.
- The cluster rule and the 9th stretch apply in every genre; new briefs' voicings differ.
  `test_close_by_default` and the 40-seed tests cover the span (<= 14) and the rule.
- Ballad: an explicit tempo still wins; the word is stripped before mood and genre matching.

## Response (Claude)

None.

## Re-check (Codex)

Nothing to re-check.

## Outcome (user)

_Only for findings still disputed after two rounds._
