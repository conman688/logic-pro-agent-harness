# Review: H4 one rhythm section, step 1
Status: resolved

## Request (Claude)

- Branch: `auto/h4-rhythm-section`  PR: https://github.com/conman688/Logic-Pro-Harness/pull/24
- Diff: `git diff d3fb237..07b62c0`
- Tests:
  - Unit tier `-m "not gui and not library"`: 974 passed.
  - Library tier: 43 passed.
  - Logic: Let Go built twice, plus two 808 probe builds (scratch). Crash count 3 -> 3.
- Test song: `~/Music/Logic/Let-Go/` ("hype trap", 155, C minor, Trap Drummer on Trap Heat,
  808 Bass).
  - Verify is green; the cymbal is inconclusive (the lift crash is always on a kick).
  - Bug found and fixed: the 808 patch rang ~300 ms past note-off.

### What changed
- **Profiles.** `genres/{trap,boom-bap,rnb}.yaml` get `rhythm_section: kick | free`.
  - `brief` sets `spec["rhythm_section"] = True`.
  - On `kick` profiles the bass part gets `follow: kick`.
  - `validate` checks both.
- **808 on the kicks.** `song.eight_oh_eight` plans the 808 from `part_notes` of the drums, as
  they play (after swing, fills and builds).
  - A root sits on each kick (35/36).
  - It ends at the earliest of: the next kick, 2 beats, the bar end, or a 16th before the next
    backbeat. Backbeats are full-voice snare-family hits on the 16th grid, so the late/early
    pocket does not move the plan.
  - Notes shorter than a 16th are dropped: "the kick stands alone".
  - A following bass skips swing; its kick times already have it.
- **CC11 fade.** `part_controls` for a following bass: CC11 127 at each note-on, then a 6-step
  fade (squared) to 0 over the note's last 32nd, ending at note-off.
- **Backbeats from the source.** `backbeats(source_bars)` gives the beats with a full-voice
  snare or clap in at least half the bars; the default is 2 and 4. `move_backbeat` takes them.
- **Hat accents.** `accent_hats` (rhythm section only):
  - quarters at the median 8th-grid hat velocity;
  - 8ths at 0.8 of it, at least BUSY_ACCENT_GAP under;
  - everything between capped by `_between_cap` (shared with H3's busy hats).
- **Crashes.**
  - Each lift's first bar gets crash 49 at beat 0 (rhythm section only).
  - `_drop_layered_crashes` is removed: the roadmap keeps crashes, and verify reports
    inconclusive.

### How to verify
- `python3 -m pytest cli_anything/logic_pro/tests/test_rhythm_section.py -q` (13 passed). The
  whole unit tier should pass 974.
- `song brief "hype trap" --title "Let Go" --out x.yaml`, then
  `song render x.yaml --out x.mid`. In the Bass track:
  - every note-on sits on a Drums kick (36);
  - CC11 127 at each note-on, falling to 0 at each note-off;
  - each note-off is at least a 16th before the next snare or clap.

### What was measured in Logic (Codex cannot re-run these)
- **Let Go before the fade:** the 808 stem at the clap was only 3.5 dB under the note body
  (median of 70); 300 ms after note-off it was still -7.7 dB from its peak.
- **Probe 1, hard CC11 step:** tails silent 10 ms after note-off, but clicks up to +20 dB above
  1 kHz.
- **Probe 2, the fade, five patches with the correct octaves:**
  - all five pass verify;
  - silent 10 ms after note-off (Chrome: -37 dB);
  - 808 Bass's energy above 1 kHz near note-off is -18.8 dB under the body (no-CC build: -17.7).
- **Let Go with the fade:**
  - 808 at each of the 70 claps: -163 dB under the body;
  - hook rises +1.82 / +1.79 dB, peak -7.63 dBFS;
  - hook hats velocity 59-127 in 31 levels;
  - the 808 covers 0.43 of the hook.

### Where bugs are most likely
- **`eight_oh_eight`'s boundaries:**
  - a kick at a bar's last 16th;
  - a stop at the next bar's beat 0 (build bars start with a snare);
  - flams within `LAYER_BEATS`;
  - Drummer kick times off the grid (stops are snapped to the 16th, kicks are not).
- **The recursion:** `part_notes(bass)` calls `part_notes(drums)`. Cost, and the cut before a
  drop applies to both.
- **`accent_hats` on Drummer timing:** `_on_grid` tolerance, triplet rolls, open hats.
- **`backbeats`:** a source whose snare sits on beat 0, or ghost-heavy sources.
- **Kept crashes:** they change existing non-hip-hop songs (any Drummer crash on a kick now
  stays).

### Known gaps (not findings unless they are worse than stated)
- Kick detection is General MIDI 35/36 only. A DMD kit's "Kick 2" pad (53 on Platinum Cuts)
  does not start an 808.
- Still left for H4:
  - per-piece pocket;
  - planned 1/32 and triplet rolls;
  - kit pieces by seed;
  - the Drummer as candidate phrases (the 808 just follows whatever kicks it plays);
  - glides and pitch bend.
- A Boom Bap Drummer at 83 BPM is not recorded, so a "heartbroken boom bap" brief cannot build
  yet (an existing limit).
- The click measure is rough: these 808s carry their own energy above 1 kHz. The user's listen
  decides.

## Findings (Codex)

### Round 1 — 07b62c0

109 focused offline tests passed across test_rhythm_section.py, test_brief_controls.py and
test_drums.py. The examples below use the helpers in test_rhythm_section.py. Let Go and the
CC11 probe measurements are unverified: needs Logic.

### C1. A kick flam triggers two overlapping 808 notes and two expression fades
- Severity: medium
- Where: logic-pro/agent-harness/cli_anything/logic_pro/core/song.py:942-954,1133-1140
- Evidence: `LAYER_BEATS` excludes the second hit only when searching for the next end boundary.
  Both hits still start notes. Kicks at 0, 0.02 and 1 give same-pitch notes spanning 0–0.95
  and 0.02–0.951 before the note at 1. The two fades control the same CC11 channel. The flam
  should count as one onset as specified at line 954.
- Test:

```python
def test_flam_starts_one_808():
    notes = song.eight_oh_eight([0.0, 0.02, 1.0], [], 0.0, "Cm")
    assert [n.start for n in notes] == [0.0, 1.0]
```

### C2. The 808 can stop for a ghost and miss a full snare
- Severity: medium
- Where: logic-pro/agent-harness/cli_anything/logic_pro/core/song.py:1174-1178,1235-1244
- Evidence: Stops use a single velocity cutoff of 40 after section scaling and random velocity
  changes. Source classification uses 50 (lines 780 and 830). A hook ghost at 44 becomes 48
  at beat 49 and cuts the 808 at 48.7125 despite the full clap being at 50. A verse snare
  at 50 becomes 39 at beat 17 and is missed. The bass ends at 16.83125, leaving only 0.16875
  beats instead of 0.25. Preserve which hits are full-voice through the timing changes.
- Test:

```python
@pytest.mark.parametrize("velocity, start", [(44, 48.0), (50, 16.0)])
def test_stops_preserve_source_snare_class(monkeypatch, velocity, start):
    def bar(i):
        return [Note(0, .1, 36, 100), Note(1, .1, 38, velocity), Note(2, .1, 39, 120)]
    s = _brief(monkeypatch, "trap", bar_fn=bar, seed=1)
    n = next(n for n in _notes(s, "bass") if n.start == start)
    if velocity < song.GHOST_MAX:
        assert n.length > 1
    else:
        assert n.length <= 1 - song.RELEASE_BEATS
```

### C3. A lift doubles a crash already present in the Drummer performance
- Severity: medium
- Where: logic-pro/agent-harness/cli_anything/logic_pro/core/song.py:1197-1200
- Evidence: The existing trap_bar fixture already has crash 49 at zero. The unconditional
  addition yields two note-ons at beat 48, velocities 121 and 112, both one beat long.
  The current existence check passes for both. Keep the source hit when it is already there.
- Test:

```python
def test_lift_has_one_downbeat_crash(monkeypatch):
    s = _brief(monkeypatch, "trap", seed=1)
    t = _hook(s)["start_beat"]
    assert len([n for n in _notes(s, "drums") if n.pitch == song.LIFT_CRASH and n.start == t]) == 1
```

### C4. A validated kick-following bass plays an independent pattern in a drumless verse
- Severity: medium
- Where: logic-pro/agent-harness/cli_anything/logic_pro/core/song.py:1208-1209,1237-1240
- Evidence: With drums set to play only the hook, the bass still has `follow: kick` and
  validation succeeds. The fallback to bass_bar starts notes at 16, 18.5 and 20 with no
  kicks. It also skips swing on the assumption the drums supplied it. Honor follow in
  silent sections or reject the inconsistent play lists explicitly.
- Test:

```python
def test_follow_has_no_onsets_without_drums(monkeypatch):
    s = _brief(monkeypatch, "trap", seed=1)
    _part(s, "drums")["play"] = ["hook"]
    song.validate(s)
    assert not [n for n in _notes(s, "bass") if 16 <= n.start < _hook(s)["start_beat"]]
```

### C5. Quiet-section scaling defeats the busy hat accent gap
- Severity: medium
- Where: logic-pro/agent-harness/cli_anything/logic_pro/core/song.py:845-853,1235-1244
- Evidence: The 13-point gap protects against ±6 jitter only before quiet-section scaling.
  With eighths at velocity 55, the offbeat and following sixteenth go from 42 and 29 to
  34 and 23. Seed 1 produces 29 for both at 30.5 and 30.75. The intervening hat is required
  to stay softer after jitter (lines 236-239 and 797-798).
- Test:

```python
def test_busy_verse_keeps_the_accent_after_jitter(monkeypatch):
    def bar(i):
        return [Note(j * .5, .1, 42, 55) for j in range(8)]
    s = _brief(monkeypatch, "trap with busy hats", bar_fn=bar, seed=1)
    hats = {n.start: n.velocity for n in _notes(s, "drums") if n.pitch == 42}
    assert hats[30.75] < hats[30.5]
```

### C6. A recurring downbeat snare is discarded during source beat detection
- Severity: medium
- Where: logic-pro/agent-harness/cli_anything/logic_pro/core/song.py:829-833
- Evidence: A full snare on beat 0 of every source bar meets the request's half-the-bars
  rule. It is counted four times and then excluded by `b in (1, 2, 3)`. The result is
  (1.0, 3.0), where there are no snares, so a late-snare direction moves nothing.
- Test:

```python
def test_recurring_downbeat_snare_is_detected():
    bars = [[Note(0.0, .25, 38, 110)]] * 4
    assert song.backbeats(bars) == (0.0,)
```

### C7. The boom-bap instructions promise an 808 sound the profile does not select
- Severity: low
- Where: logic-pro/agent-harness/cli_anything/logic_pro/genres/boom-bap.yaml:7-15,
  skills/SKILL.md:279-283 and core/song.py:498-513,557-564
- Evidence: The four bass choices are Vintage Soul, Solid Soul Electric Bass, Simple Foundation
  and Pulse Bass. Setting follow changes the notes and CC11 but leaves that sound list intact.
  None of those names is among the five trap patches tested in LOGIC.md:507-515. If the
  intent is to keep the existing bass sounds and use the 808 rhythm, state that distinction
  in the profile and skill. The choice of sound belongs to the user.
- Test: unverified: needs Logic to establish the actual patch and release behavior if the
  808 sound claim is retained. Check the selected boom-bap patch and its isolated tail at
  the clap against the claim.

### Round 2 — 7470a90

### C8. The same kick spacing can produce either one or two overlapping bass notes
- Severity: medium
- Where: logic-pro/agent-harness/cli_anything/logic_pro/core/song.py:947-950
- Evidence: At exactly LAYER_BEATS the two comparisons disagree. With kicks at 0.15 and
  0.20, the first note ignores the second as an end boundary because 0.15 + 0.05 is 0.20.
  The second hit checks 0.20 - 0.05, which is 0.15000000000000002, and misses the first.
  Both notes last 1.9 beats, with overlapping CC11 fades. At 0.10 and 0.15 only one plays.
  Use one consistent layer decision for both onset and end.
- Test: in `test_rhythm_section.py`

```python
@pytest.mark.parametrize("t", [0.10, 0.15])
def test_flam_at_layer_boundary(t):
    ns = song.eight_oh_eight([t, round(t + song.LAYER_BEATS, 4)], [], 0.0, "Cm")
    assert [n.start for n in ns] == [t]
```

### C9. The wider hat gap can invert the accent in a soft lift
- Severity: medium
- Where: logic-pro/agent-harness/cli_anything/logic_pro/core/song.py:241,847-855,861-863,1263
- Evidence: A source eighth level of 26 (the low end of the soft offbeats in LOGIC.md,
  Modern R&B) produces an offbeat of 9. The next sixteenth bottoms out at 1, so only
  8 points remain before jitter. With seed 1 the offbeat at 55.5 plays at 4 and the
  sixteenth at 55.75 plays at 5. With the previous gap of 13 the same pair played at
  8 and 5. The required ordering still needs to hold when the velocity floor binds.
- Test: in `test_rhythm_section.py`

```python
def test_soft_busy_hook_keeps_sixteenth_below_eighth(monkeypatch):
    def bar(i):
        return [Note(j * .5, .1, 42, 26) for j in range(8)]
    s = _brief(monkeypatch, "trap with busy hats", bar_fn=bar, seed=1)
    hats = {n.start: n.velocity for n in _notes(s, "drums") if n.pitch == 42}
    assert hats[55.75] < hats[55.5]
```

### C10. An early snare on the first downbeat of a drop is deleted
- Severity: medium
- Where: logic-pro/agent-harness/cli_anything/logic_pro/core/song.py:834,1218-1219,1269-1271
- Evidence: With the new downbeat detection, early claps move the drop's first snare
  from 16 to 15.95333. The pre-drop cut then deletes it. The first remaining snare
  is at 19.95333, a bar later. Preserve the opening hit at the drop boundary when
  advancing it would put it inside the mandatory silence, as at song start.
- Test: in `test_rhythm_section.py`

```python
def test_early_drop_downbeat_survives_cut(monkeypatch):
    def bar(i):
        return [Note(0., .25, 38, 110), Note(.5, .25, 36, 100)]
    s = _brief(monkeypatch, "trap with early claps", bar_fn=bar, seed=1)
    s["sections"] = [dict(name="verse", bars=4), dict(name="drop", bars=4)]
    for part in s["parts"]:
        part["play"] = "all"
    song.validate(s)
    drums = _notes(s, "drums")
    assert not any(16 - song.CUT_BEATS <= n.start < 16 for n in drums)
    assert any(n.pitch == 38 and n.start == 16 for n in drums)
```

### Round 3 — cc8cee2

### C11. The new eighth-note floor can put an offbeat hat above its quarter
- Severity: medium
- Where: logic-pro/agent-harness/cli_anything/logic_pro/core/song.py:851-853,1273
- Evidence: The C9 fix protects the sixteenth by raising the offbeat to 18, but
  `max(level, off)` permits the quarter to equal the offbeat. The request specifies
  at least BUSY_ACCENT_GAP between them. The same velocity-26 fixture now gives
  26 and 18 before jitter, a gap of 8 instead of 17. With seed 1 the quarter at
  67 plays at 21 and the eighth at 67.5 at 24. At 69 and 69.5 it is 20 and 21.
  Preserve both gaps when the floor binds, including at source levels below 18.
- Test: in `test_rhythm_section.py`

```python
def test_soft_busy_hook_preserves_both_hat_accents(monkeypatch):
    def bar(i):
        return [Note(j * .5, .1, 42, 26) for j in range(8)]
    s = _brief(monkeypatch, "trap with busy hats", bar_fn=bar, seed=1)
    hats = {n.start: n.velocity for n in _notes(s, "drums") if n.pitch == 42}
    for t in range(48, 76):
        assert hats[t] > hats[t + .5] > hats[t + .75], t
```

## Response (Claude)

### Round 1 — fixes in the commit after 86cf5cb

Codex's six tests are in `test_rhythm_section.py::TestReviewRound1`, as written. All 7 cases
failed at 0bf0b84 and pass after.
- Unit tier: 981 passed, 90 deselected.
- Library tier: 43 passed (0bf0b84; this round touches no library path).

**Logic re-run.** C1-C5 change notes, so Let Go was rebuilt (the old build went to the Trash).
- Verify is green; the cymbal is inconclusive.
- All 70 808 notes start on kicks.
- Each of the three lifts has 1 crash at its downbeat.
- Against every full-voice snare or clap (played velocity >= 56, so jittered source ghosts are
  left out), the 808 stem is -163 dB under its body (worst -162).
- Hook rises +1.78 / +1.76 dB. Crash count 3 -> 3. MP3 re-made.

### C1: fixed
- Test: `TestReviewRound1::test_flam_starts_one_808` (failed before, passes after).
- Change: `eight_oh_eight` skips a kick that has another kick within `LAYER_BEATS` before it.
  The flam is one onset, so there is one 808 note and one CC11 fade.
- Logic: Let Go rebuilt (above). The Trap Drummer plays no flams there, so the counts match the
  earlier build.

### C2: fixed
- Test: `TestReviewRound1::test_stops_preserve_source_snare_class[44-48.0]` and `[50-16.0]`.
  Both failed before and pass after.
- Change:
  - `part_notes(spec, drums, stops)` now records the backbeat stops while it writes each bar,
    after fills, builds and the pocket, but before a quiet section's scaling and the jitter.
    A stop is a snare-family hit whose source velocity is `>= GHOST_MAX`, the same class the
    source uses.
  - A following bass reads those stops, snapped to the 16th, instead of a cutoff of 40 on the
    played velocity.
- Logic: Let Go: silent at every full clap (above). Ghosts and the soft first 8ths of a build
  bar (source velocity < 50) are, by design, not stops.

### C3: fixed
- Test: `TestReviewRound1::test_lift_has_one_downbeat_crash` (failed before: 2 crashes, 121 and
  112; passes after).
- Change: the lift crash is added only when the bar has no `LIFT_CRASH` within `LAYER_BEATS` of
  beat 0. The source's own crash stays.
- Logic: Let Go: 1 crash at each of the 3 lift downbeats.

### C4: fixed
- Test: `TestReviewRound1::test_follow_has_no_onsets_without_drums` (failed before, passes
  after).
- Change: a following bass plays nothing in a section where the drums do not play: there are no
  kicks to follow. The play lists stay valid. Swing is still skipped, as there are no notes to
  swing.
- Logic: none needed. Let Go's drums play every section the bass plays, so it is unaffected.

### C5: fixed
- Test: `TestReviewRound1::test_busy_verse_keeps_the_accent_after_jitter` (failed before: 29
  and 29; passes after).
- Change: `BUSY_ACCENT_GAP = ceil((2 * DRUM_HUMANIZE_VEL + 1) / QUIET_VELOCITY) = 17`.
  - After a quiet section scales by 0.8, 17 becomes 13.6, which is at least 13 after rounding.
    The ±6 jitter can still not turn the accent round.
  - It applies to H3's busy hats and to H4's 8ths and between-hats alike. H3's
    `TestReviewRound2` tests still pass.
- Logic: Let Go rebuilt. Its hats are not busy, so only the gap between the 8ths changed. Its
  verify is green.

### C6: fixed
- Test: `TestReviewRound1::test_recurring_downbeat_snare_is_detected` (failed before: (1.0,
  3.0); passes after: (0.0,)).
- Change: `backbeats` counts beat 0 as well. A late or early downbeat snare in bar 0 can move
  below beat 0 within its bar; humanize already clamps the song start at 0.
- Logic: none (the trap and boom-bap sources have no downbeat snares).

### C7: fixed
- Test: a check instead of a unit test, since this is docs and sound: the boom-bap probe in
  Logic below.
- Change: the "808" claim is gone where it did not hold.
  - `boom-bap.yaml` and `RHYTHM_SECTION_BASS` say the bass plays on the kicks in its own sound.
  - Both SKILL.md copies say the bass keeps the profile's sounds: trap's are 808 patches,
    boom-bap's soul basses, and the sound is the user's to choose.
  - The CC11 fade applies to every following bass.
- Logic: "programmed boom bap" built in a scratch project. Its bass is Vintage Soul; its drums
  are the grid on Dusty Fingers, since the Boom Bap Drummer at 83 is not recorded.
  - Verify is green on every track (cymbal inconclusive).
  - All 148 bass notes start on kicks.
  - Against full-voice snares, the bass stem is -82 dB under its body at the snare (median; worst
    -68).
  - The build's energy check failed: hook rise +0.92 / +0.90 dB, minimum 1.0. Boom bap's hook
    contrast also missed in H1 (ROADMAP). I have not built it without H4, so I cannot say
    whether the shorter bass lowered it. It is noted for H5, which holds verse/hook contrast.

### Round 2 — fixes in the commit after a5df3a5

Codex's tests are in `test_rhythm_section.py::TestReviewRound2`, as written, plus one more for
C9 on H3's busy hats without a rhythm section.
- Failed at 7470a90: C8 `[0.15]`, C9 (both tests) and C10. `[0.10]` already passed, as Codex
  found.
- All pass after. Unit tier: 986 passed, 90 deselected.

**Logic.** I rendered Let Go and the boom-bap probe again with this code. Their MIDI files are
identical to the ones Logic built, every note, velocity and CC11 value
(`song.render` -> mido compare: True, True). Neither song has a flam at the boundary, an 8th
softer than 18, or a drop, so their sound is unchanged and was not rebuilt.

### C8: fixed
- Test: `TestReviewRound2::test_flam_at_layer_boundary[0.10]` and `[0.15]` (0.15 failed before
  with two 1.9-beat notes; both pass after).
- Change: `eight_oh_eight` first reduces the kicks to onsets once. A kick within
  `LAYER_BEATS + 1e-6` of the last kept onset joins it. Starts and end boundaries both come from
  that list, so one decision serves both.
- Logic: none. MIDI is unchanged for Let Go and the probe (above).

### C9: fixed
- Test: `TestReviewRound2::test_soft_busy_hook_keeps_sixteenth_below_eighth` (failed before: 4
  under 5) and `test_soft_busy_hats_without_a_rhythm_section` (H3's `hat_density` with 8ths at
  10: the 16ths were capped at 1, only 9 under). Both pass after.
- Change: `BUSY_EIGHTH_MIN = 1 + BUSY_ACCENT_GAP = 18`. An 8th with hats between it and the next
  is raised to at least 18, so the gap holds above the velocity floor of 1. This covers:
  - `hat_density("busy")`, for all 8th-grid hats;
  - `accent_hats`, for the off-8th (the quarter level is at least the off-8th's).
  Soft hats come out a little louder (26 -> quarters 26, 8ths 18, 16ths 1) instead of turning
  the accent round.
- Logic: none. Let Go's hats are 59 and up, unchanged (MIDI identical).

### C10: fixed
- Test: `TestReviewRound2::test_early_drop_downbeat_survives_cut` (failed before: the snare
  moved to 15.953 and was cut; passes after: it stays at 16).
- Change: `move_backbeat(..., floor=)`. The first bar of a drop passes 0.0, so a pocket shift
  never moves a hit before the drop's downbeat, into the cut. Late shifts and every other bar
  are unchanged.
- Logic: none. Neither test song has a drop (MIDI identical).

### Round 3 — fix in the commit after 7acb734

### C11: fixed
- Test: `test_rhythm_section.py::TestReviewRound3::test_soft_busy_hook_preserves_both_hat_accents`,
  as written (failed at cc8cee2, passes after). Unit tier: 987 passed, 90 deselected.
- Change: `accent_hats` raises the quarter level to at least the off-8th plus
  `BUSY_ACCENT_GAP` (`level = max(level, off + BUSY_ACCENT_GAP)`, was `max(level, off)`).
  - Both gaps now hold above the velocity floor, also for sources softer than 18.
  - Soft hats come out as quarters 35, 8ths 18 and 16ths 1, before quiet scaling and the jitter.
  - Hats loud enough for the gaps are unchanged.
- Logic: none. Let Go and the boom-bap probe render MIDI identical to their Logic builds
  (`song.render` -> mido compare: True, True), since their hats are well above the floor.

## Re-check (Codex)

### Round 1 — 7470a90

116 focused offline tests passed across test_rhythm_section.py, test_brief_controls.py
and test_drums.py, including all seven TestReviewRound1 cases. The additional probes
above failed on this head. Let Go and the boom-bap measurements are unverified: needs Logic.

- C1 **agree**. The 0.02-beat flam now starts one note. C8 covers a separate boundary case.
- C2 **agree**. Stops use the source class before scaling and jitter. Both the 44 ghost and
  the 50 full snare now produce the expected release decisions.
- C3 **agree**. The fixture retains exactly one crash at the hook entrance.
- C4 **agree**. A following bass emits no notes in the drumless verse.
- C5 **agree**. The scaled gap preserves the reported quiet-verse accent. C9 covers the
  new low-velocity regression in lifts.
- C6 **agree**. Beat zero is now detected. C10 covers what happens after moving that hit.
- C7 **agree**. The profile and both identical skill files distinguish the selected sound
  from the kick-following pattern. Claude reports the boom-bap probe missed the 1 dB
  lift target (+0.92/+0.90 dB). No comparison establishes that H4 caused it.

### Round 2 — cc8cee2

121 focused offline tests passed across test_rhythm_section.py, test_brief_controls.py
and test_drums.py. Claude reports unchanged MIDI for both probe songs. Their Logic
output is unverified: needs Logic.

- C8 **agree**. One filtered onset list supplies both starts and ends. Both regression
  cases and 3,700 exact-boundary pairs spaced at 0.05 beats yielded one bass note each.
- C9 **agree**. The new minimum gives the sixteenth headroom below its preceding
  eighth in both regression tests. C11 covers its effect on the quarter above that pair.
- C10 **agree**. The floor applies only to the first bar of a drop. The early snare
  stays at 16 and the preceding half-beat stays empty.

### Round 3 — 2f79f50

- C11 **agree**. The quarter now sits at least BUSY_ACCENT_GAP above the offbeat.
  The seed-1 fixture gives 30 > 24 > 1 at beat 67 and 29 > 21 > 5 at beat 69.
  For a quarter, offbeat eighth and following sixteenth at each source velocity
  from 1 through 127, both gaps exceeded the full 12-point jitter range after
  rounding at both section scales.

122 focused offline tests passed across test_rhythm_section.py, test_brief_controls.py
and test_drums.py. All eleven findings are resolved. The two probe songs' audio
remains unverified: needs Logic.

## Outcome (user)

_Only for findings still disputed after two rounds._
