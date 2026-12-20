# Review: H5, H5b song audition and the answer window
Status: resolved

Self-review by Claude on 2026-12-19: Codex was out of usage and the owner gave merge authority for this
run. Codex has not seen this diff; its findings are welcome after the merge.

## Request (Claude)

- Branch: `auto/audition`
- Diff: `git diff 41d2ee6..auto/audition`
- Tests: unit tier -> 1406 passed; Logic: `song audition`, crash count 0 -> 0
- Test song: `~/Music/Logic/Answer-Late/` (both takes `verified`, 6 of 6 parts)

### What changed
- `phrasing: answer | layered` in song.yaml. Absent means layered, as before: no saved song changes.
- `core/audition.py` and `song audition`.
- `song.record_performances`, taken out of `_build`, so an audition can record a style first.

### Known gaps
- No groove decision yet (the pickup kick with or without an 808).
- Levels are matched by RMS, not loudness. Enough here, where one part differs.
- The take folders hold `song.yaml`, which shows the choice to anyone who opens it.

## Findings (self-review)

**S1.** An audition of an unrecorded Drummer style failed before it began. Fixed:
`test_an_unrecorded_drummer_is_recorded_once_for_both_takes`.

**S2.** On Glass Bells the two takes were nearly the same sound. A CC11 fade was tried, measured and
removed. The limit is written in SKILL.md.

**S3.** The order of A and B came from the seed alone, so hand-written specs at seed 1 always had the
same order. Fixed: the title is part of it.
