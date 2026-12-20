# Review protocol: Claude Code builds, Codex reviews

Every roadmap milestone (and any PR big enough to deserve it) gets one review file in this folder.
Both agents read and write it; the user starts each step and decides merges.

## Roles

| Who | Does | Never |
|---|---|---|
| Claude Code | Builds the milestone (code, tests, real-Logic runs, the milestone test song), opens the PR, writes the request, answers each finding | Merges without the user; drops a finding silently; fixes without a failing test |
| Codex | Reviews the PR diff against the request, writes findings, re-checks answers; commits and pushes the review file only | Edits code, tests, docs or other files; drives Logic; force-pushes; merges |
| User | Starts each step, listens to the test songs, settles disagreements, approves the merge | |

## File

`reviews/<milestone>-<slug>.md`, copied from `reviews/TEMPLATE.md`, e.g. `reviews/H3-modern-drums.md`.
One file per milestone; later rounds are appended to the same file.

The second line of the file is its status. Each agent changes it only as shown:

```
awaiting-review     Claude wrote the request              -> Codex reviews
awaiting-response   Codex wrote findings                  -> Claude answers
awaiting-recheck    Claude answered every finding         -> Codex re-checks
resolved            Codex agrees, or the user settled it  -> user merges
```

Find work with `grep -l "^Status: awaiting-" reviews/*.md`.
`reviews/TEMPLATE.md` has `Status: template`, which never matches.

## Handoff

The agents may work in different checkouts or worktrees, so uncommitted edits are invisible to
the other side. The PR branch on GitHub is the only shared copy:

1. Before reading a review file: `git fetch origin && git switch <branch> && git pull --ff-only`.
2. After writing your turn: commit and push. Codex commits **only** its review file, with the
   message `review(<milestone>): findings round <n>` or `review(<milestone>): re-check round <n>`.
   Claude's commits carry its fixes plus the review file.
3. Never force-push. If a push is rejected, `git pull --rebase` and push again; the status line
   means only one agent should be writing at a time, so a conflict is a sign to stop and ask the user.
4. Tell the user your turn is pushed, with the PR, the status and the head commit; they start the
   other agent.

## Steps

1. **Request (Claude).** When the milestone's checks pass (unit tier, its E2E marker, the
   milestone test song): open the PR, copy the template, fill in *Request* (branch, base and head
   commits, PR link, what changed, how to verify, where bugs are most likely, known gaps, what was
   measured in Logic), set `Status: awaiting-review`, commit the file to the PR branch. Tell the
   user to start Codex.
2. **Review (Codex).** Pull the PR branch. Review `git diff <base>..<head>` against the request,
   AGENTS.md (Invariants) and LOGIC.md (the measurements the code relies on). Write findings in
   *Findings* using the format below, set `Status: awaiting-response`, then commit and push the
   review file (see Handoff). Only this file changes.
3. **Response (Claude).** Pull the PR branch. For each finding, in order:
   - write the failing test the finding implies and run it against the head commit;
   - test fails as claimed: fix, keep the test, answer **fixed** with the commit and test name;
   - test passes or the claim does not hold: answer **unfounded** with the evidence
     (test name and output, a measurement in Logic, or the line of code that already handles it);
   - real but out of scope: answer **deferred**, add it to ROADMAP.md, and say why. Needs the user's OK.
   When a fix touches a GUI path or sound output, re-run the affected step in Logic (its E2E
   marker or the test-song step) and report what was measured. Commit, push, set
   `Status: awaiting-recheck`.
4. **Re-check (Codex).** Pull the PR branch. For each answer write **agree** or **disagree** with
   a reason in *Re-check*. New problems found in the fixes become new findings (next free ID). All
   agreed and no new findings: `Status: resolved`. Otherwise `Status: awaiting-response` for
   another round. Commit and push the review file.
5. **Close (user).** After two rounds, any finding still disputed goes to the user, who decides
   and writes the outcome under it. Then the user merges.

## Finding format (Codex)

```
### C<n>. <one-line claim>
- Severity: high | medium | low (see below)
- Where: logic-pro/agent-harness/cli_anything/logic_pro/<file>.py:<line>
- Evidence: what in the code makes it wrong; the input that triggers it and the wrong output
- Test: a minimal failing pytest in the style of the nearest tests/ file, or "unverified: <what would confirm it>" (e.g. a measurement only real Logic can give)
```

Severity:
- **high**: breaks an invariant in AGENTS.md; can crash or hang Logic; can lose or overwrite the
  user's work (projects, songs, preference files, the harness home); `verify` passes a part that
  is silent, wrong or not isolated.
- **medium**: wrong musical data (pitch, timing, key, chord, level, section), a wrong number in a
  report, a warning that should be there and is not, a check that can never fail.
- **low**: everything else that is still a correctness problem.

IDs are never reused or renumbered: C1, C2, ... across all rounds.

## Answer format (Claude)

```
### C<n>: fixed | unfounded | deferred
- Test: tests/<file>.py::<name> (failed before, passes after) | the check that shows the claim does not hold
- Change: <commit sha> <what changed> | none
- Logic: <what was re-run in Logic and measured, if the fix touches a GUI path or sound>
```

## Rules for both

- Point at code, not memory: file and line, test names, command output, LOGIC.md sections.
- Correctness first. No style, naming or formatting findings unless they hide a bug. Musical taste
  is not a finding: the user's listen decides it (LISTENING.md).
- Codex never drives Logic: no `gui` or `smoke` tests, no `song build`, `launch`, `project`,
  `track`, `mix`, `fx`, `audio bounce` or any command that talks to Logic or the Mackie Control
  port. Only Claude runs those, one at a time (Logic is one app and the mouse is shared).
- Nothing reads or writes `~/Music/Logic/` during a review.
