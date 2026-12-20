# Review: <milestone> <title>
Status: template

<!-- Copy to reviews/<milestone>-<slug>.md and set the status above to awaiting-review.
     "template" never matches the discovery search, so this file is never picked up. -->

## Request (Claude)

- Branch: `<branch>`  PR: <url>
- Diff: `git diff <base-sha>..<head-sha>`
- Tests: unit tier `-m "not gui and not library"` -> <n> passed; library tier -> <n> passed;
  Logic: <E2E marker> -> <result>; crash count <before> -> <after>
- Test song: `~/Music/Logic/<Song Name>/` (verify result; bugs it found, all fixed)

### What changed
- ...

### How to verify
- Commands Codex can run (unit and library tiers, `song brief`, `song render`, `midi inspect`) and
  what they should print.

### What was measured in Logic (Codex cannot re-run these)
- ...

### Where bugs are most likely
- ...

### Known gaps (not findings unless they are worse than stated)
- ...

## Findings (Codex)

_Codex writes C1, C2, ... here._

## Response (Claude)

_Claude answers each finding here: fixed, unfounded or deferred._

## Re-check (Codex)

_Codex writes agree or disagree per answer here._

## Outcome (user)

_Only for findings still disputed after two rounds._
