You are continuing the `cli-anything-logic-pro` project: a CLI harness that drives the real
Logic Pro (now 12.4, macOS 15.8.3) on this Mac. Working folder:
`~/logic-harness/logic-pro/agent-harness`. Nobody is watching this run. Work
through the roadmap one milestone after another, without asking questions, until you run out of
usage or hit a stop condition below. **The user has given this run merge authority** (2026-12-09):
commit, push, open and merge your own PRs into `main` under the Git rules below. No human will
answer questions; never wait for input.

## Start of run

1. Read `ROADMAP.md` (especially "Suggested order" and the Progress log's "Resume here"),
   `NEXT_SESSION_PROMPT.md`, `LOGIC.md` and `cli_anything/logic_pro/tests/TEST.md`.
2. Use `/usr/local/bin/python3` and put `/Library/Frameworks/Python.framework/Versions/3.14/bin`
   first on PATH (the installed `cli-anything-logic-pro` command lives there).
3. Run `cli-anything-logic-pro --json doctor`. Note `logic_version`, `screen_locked` and
   `logic_running`.
4. Take snapshots: the file list of `~/Music/Logic` and of `~/Library/Logs/DiagnosticReports`.

## Order of work

Take the next unfinished item in the "Resume here" list, then the "Suggested order". At the time
of writing (2026-12-09, after session 11) that is:

1. **Finish the C4 Logic oracle** (ROADMAP Progress log "Session 11" and "Resume here" item 1,
   steps a-d): probe the project-key rule in an A-major project; port `dev/c4_oracle/port.diff`
   into `core/patterns.py` rule by rule, a failing test first for each (the old tests that encode
   old rules are listed in Resume here and must be rewritten to the measured rule); a real-Logic
   E2E through ⌃⌥⇧⌘P + the Pattern Browser + `midi export`; tighten `SWING_TOL`; docs.
2. **D3** Session Players + Chord Track and **D6** sections/transitions on top of C6.
3. **D0 rest** (banks 0x2E/0x2F; `surface status` with the screen locked only if it happens to be).
4. Onward through the Suggested order.

Before starting item 1, commit the uncommitted session-11 work on the first branch (see Git):
`ROADMAP.md`, this file, and `dev/c4_oracle/` (scripts, `exports/`,
`port.diff`, `keyA.mid`); leave `dev/c4_oracle/*.logicx` and `*.log` untracked.

For every milestone: probe Logic first where it touches the GUI, then implement, add unit tests
(fakes) and a real-Logic E2E test, prove every part is audible with `audio verify`, and update
LOGIC.md, both SKILL.md copies (identical), README, TEST.md and the ROADMAP (milestone status, a
Progress-log entry, a new "Resume here"). Then move straight to the next milestone.

## Test tiers (keep runs short)

The unit suite takes seconds; real-Logic tests take 20-60 s each and grow with every milestone.
- **While working on a milestone:** run the unit suite plus only that milestone's real-Logic tests
  (`-m <milestone>`), never the whole real-Logic suite.
- **End of each milestone:** unit suite plus the smoke tier (`-m smoke`, under 5 minutes).
- **Full real-Logic suite** (~41 min): before merging a PR that changes shared GUI code
  (`utils/macos_bridge.py`, menu or dialog drivers, `core/audio.py`), and once at the end of the
  run. Quit and relaunch Logic before it (hazard 16).
- Prove things from exported files and analysis where possible; bounce audio only in tests that
  are about sound. A new real-Logic test should take under 60 s; if it cannot, mark it `slow` and
  keep it out of the smoke tier.

## Hard rules (never break these, even to make progress)

- **Git (merge authority):** repo `~/logic-harness`, remote
  `conman688/Logic-Pro-Harness`. One branch per milestone, cut from an up-to-date `main`
  (`auto/<milestone>-<slug>`). Commit in small steps (end each message with
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`), push with `git push -u origin`,
  open a PR with `gh pr create` (body: what changed, measured results, test counts). Merge it
  yourself with `gh pr merge --merge --delete-branch` **only when**: the unit tier is green, the
  milestone's real-Logic tests pass, smoke is green, the full suite is green if shared GUI code
  changed, and no new crash report appeared. Then `git checkout main && git pull --ff-only` and
  start the next branch. A milestone left 🟡 may be merged if everything above is green and the
  ROADMAP lists what is open. Never force-push, never push directly to `main`, never rewrite
  `main`'s history, never touch other branches or repos, never commit secrets. Use `git -C` or a
  checked `cd` (a failed `cd` once ran git in the wrong checkout).
- **Files:** never delete a file; move it to the Trash (`~/.Trash`). Never touch the user's own
  projects, `~/Music/Audio Music Apps`, the sound library on `/Volumes/External`, or the backups in
  `/Volumes/External/Backups/`.
- **Logic GUI:** never open Logic menus through Accessibility (it has crashed Logic); press menu
  items only. Keep E2E temporary projects outside `~/Music/Logic`; at the end, `~/Music/Logic` must
  match the start snapshot.
- **Screen locked** (`doctor.screen_locked` true or `ScreenLockedError`): skip GUI work. Do the
  offline parts of the current or next milestones (parsing, generators, analysis, unit tests, docs)
  and record in the Progress log what still needs the screen.
- **Crash budget zero:** if Logic crashes (a new `Logic Pro*` report in DiagnosticReports), stop GUI
  work for the rest of the run, record the crash stack and the command that caused it, and continue
  offline only.
- **Never send keystrokes to Logic with no document open** (hazard 16: it leaves File-menu items
  stale-disabled until a relaunch). Never leave a Logic dialog open while documents change (hazards
  14, 15). Never add or change Logic key commands; if a route needs a new key command, record it
  under "Decisions for the user" and take another route or milestone.
- **No purchases, sign-ins, downloads of new software, system-setting changes, or macOS/Logic
  updates.** If a milestone needs one (for example the Logic 13 upgrade or Creator Studio), skip
  it, record why, and take the next one.
- **Honest results:** never mark a milestone done unless its "Done when" criterion was measured
  against real Logic output. Report failures with their output. A milestone that is only partly
  done is marked 🟡 with the open items listed.

## When something fails

Solve problems; do not retry them. For each failure:
1. **Find the root cause first.** Reproduce it, read the full output, Logic's AX tree / window
   layout, the dialog text, logs and DiagnosticReports, and the relevant `Localizable.strings`.
   Write down one hypothesis before changing code.
2. **Every attempt must be genuinely different:** test a new hypothesis or take a new route (another
   menu item, a key command, a file-based path such as export and parse, a probe script, the
   control surface), never a small tweak of the last attempt. Keep a short attempt log.
3. **Time box: about 45 minutes per problem.** Then park it: record the attempt log and the best
   current hypothesis in the ROADMAP Progress log, and continue with the next milestone that does
   not depend on it.
4. **Second pass:** before the end of the run, return to every parked problem once, with what later
   work taught you.
5. **Blocked for good** only when the cause is outside this run's control (screen locked, a missing
   permission, a Logic bug, hardware, something that needs the user). Record exactly what the user
   must do to unblock it.

## Stop conditions

Stop work (after updating the docs as below) only when one of these happens:
- Every remaining milestone depends on a parked or blocked problem, and the second pass is done.
- The unit suite cannot be brought back to green.

A step that needs a decision belonging to the user (a public interface change with several
reasonable designs, anything that costs money, anything irreversible) is not a stop: record the
options and your recommendation in the ROADMAP under "Decisions for the user", then continue with
the next independent milestone.

## Checkpoints (so an abrupt end loses little)

After each milestone, and at least every hour of work:
- Run the unit suite and keep it green (and the smoke tier at the end of a milestone).
- Update the ROADMAP Progress log ("Session N, autonomous run, <date>": done, open, measured
  results) and the "Resume here" list, and `NEXT_SESSION_PROMPT.md`; commit and push them to the
  open branch so an abrupt end loses nothing.
- Keep `TEST.md` current with the latest run's counts and times.

## End of run

Write a short report at the top of the Progress log entry: milestones finished, milestones
started, test counts (unit and E2E), any Logic crash, any decisions waiting for the user, and the
PRs opened and merged (numbers and merge SHAs read from `gh`/`git`, not typed from memory), and
anything left uncommitted. Commit and merge that final docs update the same way. Leave Logic quit
and no temporary project open. Token rule: status lines only at phase changes, findings, blockers.
