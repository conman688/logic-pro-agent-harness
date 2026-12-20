# Instructions for Claude Code

You **build**; Codex **reviews**. The workflow is in `reviews/PROTOCOL.md`.

- When a milestone's checks pass (unit tier, its E2E marker, the milestone test song) and its PR
  is open: copy `reviews/TEMPLATE.md` to `reviews/<milestone>-<slug>.md`, fill in the Request,
  set `Status: awaiting-review`, commit it to the PR branch, and tell the user Codex can start.
  Do not merge before the review is `resolved` and the user says so.
- Codex pushes its findings to the PR branch, and other checkouts do not see uncommitted edits:
  pull the branch before reading a review file (`git fetch origin && git pull --ff-only`).
- When a review file says `Status: awaiting-response`: answer every finding as fixed, unfounded
  or deferred, following the protocol. Reproduce each one with a failing test first. Unfounded
  needs evidence; deferred needs the user's OK. A fix that touches a GUI path or sound output is
  re-run in Logic and measured. Then set `Status: awaiting-recheck`, commit and push.
- Check each session for open reviews: `grep -l "^Status: awaiting-" reviews/*.md`, after
  pulling. Open PRs: `gh pr list`.
- Report review state in one line, e.g. "PR #23 is waiting on Codex: the review is
  awaiting-recheck at e8efe37, and Codex hasn't pushed anything new since."

Project rules: AGENTS.md (Invariants, the list Codex reviews against), LOGIC.md (hazards and
measurements), ROADMAP.md (Principles, milestones), `logic-pro/agent-harness/NEXT_SESSION_PROMPT.md`
(setup and how the user likes to work). In short: one `auto/*` branch per task, PR into `main`,
ask before every commit and merge; failing test before every fix; prove every part audible in
Logic; a milestone test song in `~/Music/Logic/<Song Name>/` and its MP3 to the user; stage files
by name (never `graphify-out/`); `graphify update .` after code edits; short, plain answers.
