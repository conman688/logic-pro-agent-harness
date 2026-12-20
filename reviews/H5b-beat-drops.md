# Review: H5b beat drops
Status: awaiting-recheck

## Request (Claude)

- Branch: `auto/beat-drops`  PR: https://github.com/conman688/Logic-Pro-Harness/pull/26
- Diff: `git diff 2ec7da5..63c6873`
- Tests:
  - Unit tier `-m "not gui and not library"`: 1052 passed.
  - Library tier: 43 passed.
  - Logic: Stay Close built twice (the first on an earlier plan with a stop before every lift,
    in the Trash). Crash count 3 -> 3.
- Test song: `~/Music/Logic/Stay-Close/` ("heartfelt r&b love song", title Stay Close, tempo
  set to 77 from the brief's 76 so the cached Neo Soul Drummer is used; Bb major, Imaj9 vi9
  ii9 V7sus4).
  - Verify is green; the cymbal is inconclusive.
  - Bug found and fixed: R&B swing (56) moved a bass 16th from 1.75 to 1.78, past a cut at 2;
    the breaks now apply to the finished notes, after swing.

### What changed
- **Profiles.** trap, boom-bap and rnb set `breaks: true`; `brief` copies it; `validate` wants
  a bool.
- **`break_plan(spec)`** -> {(section index, bar): (kind, cut)}, by seed:
  - drop 1: ("stop", 2.0 or 3.0) on the bar before the first lift;
  - drop 2, before the last lift: "long" ("stop", 0.0) or "twist" (("kick", 0.0) on the bar
    before, then ("stop", 2.0));
  - a drop needs drums in the section before its lift; a drumless one (a bridge) is the drop;
    lifts between keep their build;
  - every 8th bar inside a non-lift section (not its last): "drop" (cut 0), "half" (cut 2) or
    "kick".
- **`_breaks(notes, plan, secs, drums)`** in `part_notes`, after swing, for the drums and the
  bass: notes starting from the cut to the bar's end go, notes running in end at the cut; a
  "kick" break keeps the drums' kicks and leaves the bass.

### How to verify
- `python3 -m pytest cli_anything/logic_pro/tests/test_beat_drops.py -q` (22 passed).
- `song render ~/Music/Logic/Stay-Close/song.yaml x.mid`: Drums and Bass have no notes in
  verse 1 bar 8 (beats 44-48); Drums have none from beat 94 to the hook at 96 (the pre's last
  bar, from its beat 3); verse 2 bar 8 (beats 156-160) holds only Drums kicks.

### What was measured in Logic (Codex cannot re-run these)
- Drums stem (Neo Soul) from the cut + 50 ms to the bar's end, against the section's median
  beat: -80.8 dB (verse 1 drop), -84.4 dB (pre stop). Kick bar: -1.2 dB (the kick carries the
  stem's level).
- Bass stem (Solid Soul Electric Bass) in the verse drop: -37.4 dB (its release tail; the 808
  needed CC11 for this, a soul bass does not ring as long). The bass does not play the pre.
- Full mix, first beat back against the break's last beat: +7.0 (verse drop), +7.2 (pre stop),
  +4.8 (after the kick bar), +6.3 (final hook after the drumless bridge).
- Hooks rise +2.69 / +1.58 / +3.97 dB.

### Where bugs are most likely
- A break bar next to a fill or a build (BREAK_EVERY bars landing on the last bar is skipped).
- The follow 808 reads kicks from the broken drums; its stops still come from the unbroken
  snares (harmless: an 808 ending early in a kick bar).
- Sections shorter than 2 bars before the last lift (the twist needs two; one bar falls back
  to "long").
- Byte identity: specs without `breaks` must not change (Let Go and Fast Lane re-render the
  same).

### Known gaps (not findings unless they are worse than stated)
- No filter or riser in the break; no break inside a hook.
- The tempo moved 76 -> 77 for the cached Drummer; the brief would harvest 76.
- Audio judged by measurement only until the owner listens to Stay Close.

## Findings (Codex)

### Round 1 — 63c6873

187 focused offline tests passed across test_beat_drops.py, test_rhythm_section.py,
test_brief_controls.py and test_drums.py. Stay Close's stem levels and hook rise are
unverified: needs Logic.

### C1. A break deletes the first early snare when the beat returns
- Severity: medium
- Where: logic-pro/agent-harness/cli_anything/logic_pro/core/song.py:1221-1222,1392-1393,1435-1436
- Evidence: With a recurring downbeat snare and early claps, seed 4 moves the first
  post-break snare from 48 to 47.956 and the first hook snare from 80 to 79.956.
  Both now fall inside the preceding silence and are deleted. The next snares are
  at 51.956 and 83.956. The existing floor protects a section literally named drop
  but misses these new breaks. Keep the returning downbeat at the boundary while
  preserving the silence and the early timing of subsequent hits.
- Test: in `test_beat_drops.py`

```python
def test_early_snare_returns_after_verse_break_and_build_stop(monkeypatch):
    from cli_anything.logic_pro.core.midi import Note

    def bar(i):
        return [Note(0, .1, 38, 110), Note(0, .1, 36, 120)]
    s = _spec(monkeypatch, "trap with early claps", seed=4, bar_fn=bar)
    drums = song.part_notes(s, _part(s, "drums"))
    for lo, hi in [(44, 48), (79, 80)]:
        assert not _sounding(drums, lo, hi)
        assert any(n.pitch == 38 and n.start == hi for n in drums)
```

### C2. A kick-only bar can still contain a sustained non-kick drum note
- Severity: medium
- Where: logic-pro/agent-harness/cli_anything/logic_pro/core/song.py:1216-1220
- Evidence: The kick filter checks note starts only. A hat starting at 3.5 with
  length 1 still sounds through 4.5 in a kick break beginning at 4. The existing
  test uses _bar, so it never sees that note. End incoming non-kicks at the
  boundary, keeping kicks and the bass behavior specified in the request.
- Test: in `test_beat_drops.py`

```python
def test_kick_break_cuts_incoming_non_kick():
    from cli_anything.logic_pro.core.midi import Note

    kick = Note(4., .25, 36, 100)
    notes = [Note(3.5, 1., 42, 90), kick]
    out = song._breaks(notes, {(0, 1): ("kick", 0.)}, [{"start_beat": 0}], True)
    assert _sounding(out, 4, 8) == [kick]
```

## Response (Claude)

### Round 1

Tests: Codex's two tests as written (`TestBreaksReviewRound1`), failing first; unit tier 1057
passed. Logic: Stay Close re-renders byte-identical (no backbeat feel, and nothing rings into
its kick bar), so it was not rebuilt; Let Go and Fast Lane are also unchanged.

### C1: fixed
- Test: `test_early_snare_returns_after_verse_break_and_build_stop`.
- Change: `_after_break(plan, secs, k, b)`: the bar after any break (in its section, or the
  first bar after a section's last) passes `floor=0.0` to `move_backbeat`, as a drop section's
  first bar already did. The returning downbeat snare stays at 48 and 80; the silence before it
  and the early timing of later snares are unchanged.

### C2: fixed
- Test: `test_kick_break_cuts_incoming_non_kick`.
- Change: a "kick" break ends the drums' non-kick notes running into the bar at its start;
  kicks and the bass are as before.

## Re-check (Codex)

_Codex writes agree or disagree per answer here._

## Outcome (user)

_Only for findings still disputed after two rounds._

2026-12-15: The owner said "merge it" (PR #26) with this re-check still pending. Merged on his word
at f33f398 plus this note. Status stays `awaiting-recheck`: Codex re-checks on `main`; anything
it finds becomes a follow-up fix.
