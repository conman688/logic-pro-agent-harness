# Instructions for Codex

You are the **reviewer** on this project. Claude Code writes the code; you check it.
The workflow is in `reviews/PROTOCOL.md`. Read it before doing anything.

When the user asks you to review or re-check:
1. Get the latest PR branch: `git fetch origin`, then switch to the branch named in the request and
   `git pull --ff-only`. If you do not know the branch, look at the open PRs (`gh pr list`).
2. Find the open request: `grep -l "^Status: awaiting-" reviews/*.md` (the template never matches).
3. `awaiting-review`: review the diff named in its *Request*. `awaiting-recheck`: re-check the answers.
4. Write only in that review file, in the formats from the protocol, then update its `Status:` line.
5. Commit only that file (`review(<milestone>): findings round <n>` or `... re-check round <n>`)
   and push. Never force-push. Do not edit any other file, and do not merge.

## Project in one paragraph

`cli-anything-logic-pro`: a CLI (CLI-Anything methodology) that lets an agent drive the real Apple
Logic Pro 12.4 on the user's Mac: projects, tracks, MIDI, Apple Loops, library patches, the mixer
over a virtual Mackie Control surface, bounce, and per-part audio verification of rendered stems.
On top sits a song engine (`song brief` / `song build`): a one-line brief ("heartbroken r&b",
"hype trap") becomes an arranged, mixed, bounced and verified song. The current focus is hip hop
and R&B that make the listener feel something (ROADMAP.md Phase H and Phase E). Python 3.14,
click, mido, numpy. Code: `logic-pro/agent-harness/cli_anything/logic_pro/` (`core/` modules,
`genres/*.yaml`, `tests/`). Measured Logic behaviour, and the hazards that crashed it, are in
`logic-pro/agent-harness/LOGIC.md`; milestones and their "done when" checks in `ROADMAP.md`.

## Commands (run from `logic-pro/agent-harness`)

```bash
export PATH=/Library/Frameworks/Python.framework/Versions/3.14/bin:$PATH
python3 -m pytest cli_anything/logic_pro/tests -m "not gui and not library" -q   # unit tier, ~20 s
python3 -m pytest cli_anything/logic_pro/tests -m library -q                     # reads the installed sound library, no Logic
python3 -m cli_anything.logic_pro.tests.pick                                     # which markers a diff needs
cli-anything-logic-pro --json song brief "longing r&b" --title "X" --length short # spec only, no Logic
cli-anything-logic-pro song render SPEC.yaml /tmp/x.mid && cli-anything-logic-pro --json midi inspect /tmp/x.mid
```

To review a worktree checkout, set `PYTHONPATH=<checkout>/logic-pro/agent-harness` (it wins over
the editable install). **Never** run `gui`, `smoke`, `c6*` or other real-Logic markers, `song build`,
`launch`, or any `project`/`track`/`transport`/`mix`/`fx`/`surface`/`audio bounce|verify|stems`
command: they take over Logic and the mouse, and Claude may be mid-run. Say "unverified: needs
Logic" instead. Do not read or write `~/Music/Logic/`, `~/Library/Preferences/com.apple.logic*`
or the harness home (`~/.cli-anything-logic-pro`).

## Invariants (a finding that breaks one is high severity)

- **Never open Logic's menu bar menus over Accessibility** (crashed Logic, LOGIC.md hazard 1);
  menu items are AX-pressed directly, and a disabled item is checked before a press (hazard 5).
  Never open a context menu (hazard 17).
- **No keystrokes into Logic with no document open** (hazard 16), and never a stray Escape to the
  main window (hazard 3: it opens the Tool menu).
- **No dialog left open while documents change** (hazards 14, 15); an unknown alert fails the
  command instead of being answered blindly (hazard 4).
- **Close and settle between projects** (hazard 2); a locked screen raises `ScreenLockedError`
  instead of acting blind (hazard 8).
- **Mackie Control:** one surface on the harness port; never close the port while Logic prints its
  Pan text or strip names (hazard 19). Every fader, pan, send and plug-in move is read back.
- **Readback over belief:** a command reports state read from Logic (AX, export, saved
  ProjectData, rendered audio); a mismatch goes into `warnings`, never a silent success.
- **Verify is honest:** a part counts as audible only from its own isolated stem, judged like for
  like; a check is never loosened just to pass; `--no-verify` output says "not verified".
- **Never destroy:** unsaved work blocks a close; replacements go to the Trash; no writes inside
  Logic's app or library bundles; Logic's preference files are never written without the user.
  The user's songs in `~/Music/Logic/` are never deleted, overwritten or rebuilt, above all
  Shelf-Life, Slow-Burn, Copper-Wire, Rise-Line and Night-Shift. E2E and probe projects stay out
  of `~/Music/Logic/`.
- **Unit tests never touch the real harness home:** fixtures set `CLI_ANYTHING_LOGIC_PRO_HOME` to
  a temp folder; unit and library tests never need Logic running.
- **Same inputs, same outputs:** the same spec and seed give the same MIDI, byte for byte; the
  seed comes from the title (`seed_for`), never from the clock or `hash()`.
- **Every measured constant stays tied to its measurement** (a LOGIC.md section or a comment with
  the date and numbers); changing one needs a new measurement, not a guess.
