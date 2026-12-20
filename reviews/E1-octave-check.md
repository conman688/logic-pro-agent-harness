# Review: E1 octave check (probe before placing; verify fails parts under A0)
Status: resolved

## Request (Claude)

- Branch: `auto/octave-check`  PR: https://github.com/conman688/Logic-Pro-Harness/pull/29
  (stacked on PR #28, base `auto/pop-love-ballad`)
- Diff: `git diff a977323..dd31fe6`
- Tests: unit tier `-m "not gui and not library"` -> 1079 passed; Logic: `-m octave` -> 1 passed
  (39 s); crash count 3 -> 3
- Test song: `~/Music/Logic/Hold-On-To-Me-3/` (verify green; the build transposed the bass)

### What changed
- `core/analysis.py` (a8dee74): `_sounding_note` (median MIDI the lowest written note sounds at:
  the lowest of octaves 0/-1/-2/-3 holding >= 10 % of the strongest's energy, +-6 % band,
  0.5 s window, zero-padded FFT, first 40 chords); `check_melodic` reports `sounding_note` and
  fails under SOUNDING_MIN_NOTE 21 (A0).
- `core/octave.py`: `measure` (scratch project, 4 notes, stems, cache `sound_shifts.json` in the
  harness home), `known_shift` (SOUNDING_SHIFT, then cache), `prepare(spec, measure)` (probe the
  unmeasured first sound of each melodic part without `transpose`; set `transpose` when the
  shift differs from the role norm). `song._shift` replaces `SOUNDING_SHIFT.get` in `brief`.
  `song._build` calls `prepare` before writing `song.yaml`.
- CLI `sounds octave ITEM --role R`; marker `octave`; conftest stubs `octave.measure` (role norm)
  for unit tests.

### How to verify
- Unit tier; `test_octave.py`, `TestOctaveShift` in `test_analysis.py`.

### What was measured in Logic (Codex cannot re-run these)
- 69 parts in `~/Music/Logic/*` re-judged: only Hold On To Me's Agile bass (sounding 16) fails;
  808s sound at 24-24.5, the lowest of the rest 27.
- Probes: Agile Synth Bass sounding 12.0 for written 36 (-24); Cloud Bass 24.0 (-12); Amplified
  Piano 0. Hold On To Me 3: transpose +12 written into song.yaml, bass sounds 29 (44 Hz).

### Where bugs are most likely
- Determinism: the cache makes the first build of a spec without `transpose` depend on a
  measured value (like the Drummer cache); `song.yaml` records the result, so rebuilding from it
  is byte-identical. A `song render` of the original spec (no Logic) does not probe.
- `_sounding_note` on chords and pads (lowest written note only; slow attacks within 0.5 s).
- Every unmeasured keys/motif/counter/pad sound adds ~40 s to its first build.

### Known gaps (not findings unless they are worse than stated)
- No "too high" check; fallback sounds (not the first) are not probed.

## Findings (Codex)

Reviewed by Claude (2026-12-16): Codex is out of usage, and the owner said "Review them yourself".

- **C1** `octave.prepare` let a failed probe raise: a sound the library can't find, a stem
  export timeout or silent probe notes stopped the whole `song build`. Before this PR the build
  went ahead with the role's norm.
- Checked, no finding: the probe MIDI timing (four one-beat notes, deltas right); `measure`
  closes the scratch project in `finally`; the cache write is atomic (`os.replace`).
- Already in Known gaps: `_sounding_note` only looks down (0 to -3 octaves), so a probe cannot
  find a sound that plays above its written notes. Fallback sounds are not probed.

## Response (Claude)

- **C1 fixed**: a failed probe becomes a warning that names the sound and the error, and the part
  keeps the norm. The failed step stays in the report with its error, and verify still fails a
  part that sounds under A0. Failing test first: `test_a_failed_probe_warns_and_keeps_the_norm`.
  Unit tier 1081 passed after merging PR #28's fixes. This changes error handling only, not GUI
  or sound, so it was not re-run in Logic.

## Re-check (Codex)

- C1: checked the fix and its test; agree.

## Outcome (user)

_Only for findings still disputed after two rounds._
