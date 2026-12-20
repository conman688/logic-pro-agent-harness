# Review: H3 Briefs that count
Status: resolved

## Request (Claude)

- Branch: `auto/h3-brief-controls`  PR: https://github.com/conman688/Logic-Pro-Harness/pull/23
- Diff: `git diff c367dc43af43cf873bf7e018955f12f00643e529..c1ce77e` (this review file is the only later change)
- Tests: unit tier `-m "not gui and not library"` -> 965 passed; library tier -> 27 passed;
  Logic: no E2E marker changed (the test song exercised the build path); crash count 3 -> 3
- Test song: `~/Music/Logic/Late-Pocket/` ("hype modern hip hop with busy hats and late claps",
  title Late Pocket). Verify green on all 6 tracks after one fix the song found (kit pad maps, below).

### What changed
- `core/song.py`:
  - **Drum feel.** Drum parts take `hats: sparse|busy` and `backbeat: early|late`. `_drum_feel`
    sets them from brief words via `DRUM_FEEL_WORDS`. `part_notes` applies them per bar:
    `section_feel(keep_16ths=busy)`, then `hat_density`, then `move_backbeat`, then the fill bar.
    `validate` checks the values.
  - **Named Drummer style.** `_drum_choice`: a Drummer style named anywhere in the brief wins,
    longest name first, even one outside the genre's `session_players`. A warning says when it is.
  - **Genre.** `parse_brief`: the first genre named in the brief is the genre. It was the longest
    phrase anywhere, so "dark trap with boom bap drums" became boom-bap.
  - **Unknown words.** `brief`: leftover non-filler words make one `not followed (...)` warning.
- `core/analysis.py`: `pad_class(name)`. `_classify`, `check_drums` and `analyze_stem` take an
  optional `pads` map (note -> pad name). A note the map names is classed by its pad name;
  everything else is classed by General MIDI, as before.
- `core/catalog.py`: `kit_pads(name)` reads a kit's pad map from the catalogue. It never builds
  the catalogue.
- `core/audio.py` `verify`: drum tracks are checked with `catalog.kit_pads(track name)`, and the
  result records `pad_map`.
- Docs:
  - ROADMAP Phase H is reordered (H3-H5b rows, Suggested order, a Progress log entry).
  - LOGIC.md "Verification" has a new kit pad maps paragraph.
  - Both SKILL.md copies and TEST.md are updated.

### How to verify
- Unit tier and library tier, as in AGENTS.md; the new tests:
  - `tests/test_brief_controls.py` (14)
  - `test_analysis.py::TestDrumChecks::test_a_kit_pad_map_names_each_note` and `test_pad_names_classify`
  - `test_catalog.py::test_kit_pads_reads_a_kits_pad_map_and_never_builds`
  - `test_loops.py::TestVerifyWithLoops::test_a_drum_track_is_judged_by_its_kits_pad_map`
- Run `song brief` with the real library, title "High Ground":
  - "hype trap" gives drums `Trap None None` (style, hats, backbeat).
  - "...with sparse hats and late claps" gives `sparse late`.
  - "...with busy hats and early claps" gives `busy early`.
  - The three render to three MIDI files with different md5s.
  - Rendering needs the cached Trap performance at 155 BPM in the harness home. That file is not
    in the repo, so Codex can compare the specs only.
- `song brief "modern hip hop"` gives boom-bap, `drummer Modern Hip Hop`, and a warning that the
  style is not Boom Bap's usual one.

### What was measured in Logic (Codex cannot re-run these)
- Modern Hip Hop Drummer recorded at 94 BPM: 8 bars, kit Platinum Cuts, 46.8 s.
- **First build:** every part passed except the drums' `cymbal` check. Reason: "cymbal hits have
  almost no energy above 5 kHz".
  - The Drummer plays note 53 seven times. The kit's pad 53 is "Kick 2 - Platinum Cuts".
  - At its hits: +15 dB over the 50 ms before, spectral peak 100 Hz, 0.1 % of the energy above 5 kHz.
- **Rebuild** after the fix (230 s): verify passes kick, snare, hat and tom, plus notes on 4
  melodic tracks and the swell's rise.
- **Claps:** 19.5 ms behind the grid in the drum stem. Measured at 91 backbeat claps with no other
  hit in the 120 ms before; the 10th and 90th percentiles are also 19.5 ms. 20 ms was asked.
- **Hook hats:** 73 hits, velocity 44-127, median 71. High Ground had 66 hits, all 121-127.
- **Mix:** hook rises +1.15 / +1.17 dB; peak -7.06 dBFS; no crash report (count 3).

### Where bugs are most likely
- `_drum_feel`'s word removal: it drops a leftover word when that word's pieces are a subset of
  the matched words.
- `_drum_choice` on briefs whose text contains a style name by accident ("pop" is not a Drummer
  style; "trap" is).
- `hat_density("busy")` at bar edges, with Drummer rolls (1/32, triplets) and in fill bars.
- `move_backbeat`: only pitches 37-40 within 0.05 beat of beats 2 and 4 move. A DMD kit's other
  snare pads (Platinum Cuts 52 "Snare 2") do not.
- The `parse_brief` order change for existing briefs (genre now comes from the first match, not
  the longest).
- `pad_class` keyword rules, e.g. "Snap" is not judged and "Rim" counts as a snare.

### Known gaps (not findings unless they are worse than stated)
- `song.py` still assumes General MIDI for its own drum logic: `CRASH_PITCHES` in
  `_drop_layered_crashes`, `HAT_PITCHES`, `SNARE_PITCHES`. That work belongs to H4 (one rhythm
  section).
- Words the harness cannot follow yet (808 tone, vocal chops, "modern" outside a style name) are
  only named in the warning.
- Without `--title` the seed still comes from the brief text, so changing the words changes the
  seed too.
- A brief that names a style not yet recorded needs `song drummer STYLE --tempo T` (or `song build`)
  in Logic before `song render`.
- Musical value is the user's call: Late Pocket's MP3 goes to the owner blind.

## Findings (Codex)

### Round 1 — c1ce77e

28 focused offline tests passed (brief controls, pad names, mapped kit). The cases below are outside those assertions. Late Pocket measurements are unverified: needs Logic.

### C1. An unjudged pad can make a silent hi-hat pass as a solo hit
- Severity: high
- Where: logic-pro/agent-harness/cli_anything/logic_pro/core/analysis.py:392-395,425
- Evidence: A mapped Snap is intentionally unjudged, but dropping its onset also removes the evidence that the hat is layered. I supplied nine simultaneous 38/42 pairs and rendered only bright noise on 38. With GM the hat is inconclusive. With the map below the silent hat gets `solo_hits=9`, `air_share=1.0`, `passed=True`. Keep unjudged pads in the overlap accounting without grading their sound.
- Test: In `test_analysis.py::TestDrumChecks` using the existing high-band noise helper:

```python
def test_unjudged_pad_cannot_prove_hat(self):
    pairs = [(float(i), n) for i in range(1, 10) for n in (38, 42)]
    x = render([(t, n) for t, n in pairs if n == 38], lambda n: hat(), 11)
    checks = an.check_drums(an.Audio(x, SR, 1, 24), pairs, {38: "Snap", 42: "Hi-Hat"})
    assert next(c for c in checks if c["piece"] == "hat")["passed"] is None
```

### C2. The fake Logic verification test now reads the user's catalogue
- Severity: high
- Where: logic-pro/agent-harness/cli_anything/logic_pro/core/audio.py:1006 and tests/test_analysis.py:473-501
- Evidence: The existing `test_verify_end_to_end_with_fake_logic` supplies a drum MIDI track and calls through to the new unmocked `catalog.kit_pads`. Its temporary Session path does not configure the catalogue. With both environment overrides unset, `catalog.py:627-638,702-707` checks and, if present, opens the real harness catalogue. No autouse fixture in that module or conftest redirects it. This breaks the unit-test isolation invariant. I traced this statically without touching the user's home.
- Test: In that fake test, before calling verify, add `from cli_anything.logic_pro.core import catalog` and `assert catalog.default_catalog_path().is_relative_to(tmp_path)`. Run with both overrides unset. Redirect the fixture's home and catalogue to tmp_path or stub the lookup and assert it was called.

### C3. Early backbeats add a fifth hit to the four-hit fill
- Severity: medium
- Where: logic-pro/agent-harness/cli_anything/logic_pro/core/song.py:1072-1074,714-716
- Evidence: The beat-four clap moves before the fill cutoff, so it survives replacement. At 140 BPM the test fixture produces pitch 39 at 2.9533, 3, 3.25, 3.5 and 3.75 in the last hook bar. The first note overlaps the first fill note. Late and unshifted each have four hits. The existing helper excludes the fill bar.
- Test: In `test_brief_controls.py::TestDrumControls`:

```python
def test_early_does_not_duplicate_fill(self, monkeypatch):
    b = self._spec(monkeypatch, backbeat="early")
    h = next(s for s in song.timeline(b) if s["name"] == "hook")
    end = h["start_beat"] + 4 * h["bars"]
    assert len([n for n in _notes(b, "drums") if n.pitch == 39 and end-1.1 <= n.start < end]) == 4
```

### C4. Busy hats leave missing eighths and the beginning of the bar empty
- Severity: medium
- Where: logic-pro/agent-harness/cli_anything/logic_pro/core/song.py:760-770
- Evidence: The loop skips every even step and any step without an earlier source hat. On the first R&B grid verse bar, removing ghosts leaves quarter notes. Busy produces 12 positions, missing 0.5, 1.5, 2.5 and 3.5 beats. House produces 11 and starts at 0.5. Neither delivers the documented 16ths. The fixture already contains all 16 hits so its test exercises retention only.
- Test: In `test_brief_controls.py`:

```python
@pytest.mark.parametrize("genre", ["rnb", "house"])
def test_busy_completes_grid(genre):
    src = song.section_feel(song.drum_bar(genre, 0, False), False, keep_16ths=True)
    hits = song.hat_density(src, "busy", False)
    assert {i/4 for i in range(16)} <= {n.start for n in hits if n.pitch in song.HAT_PITCHES}
```

### C5. Hyphenating a backbeat instruction changes harmony and tempo
- Severity: medium
- Where: logic-pro/agent-harness/cli_anything/logic_pro/core/song.py:433,478
- Evidence: `emotion.find` consumes `laid-back` as chill before the same phrase is read as a snare instruction from the original text. With seed 1, “trap with laid-back snares” gives chill, 139 BPM and `iiø7 V7 i9 VImaj7`. “trap with laid back snares” gives 140 BPM and `i VI`. Both set the same late backbeat. Consume the feel phrase before emotion selection while preserving standalone “laid-back”.
- Test: In `test_brief_controls.py`:

```python
def test_snare_spelling_preserves_song(monkeypatch):
    a, b = [_brief(monkeypatch, "trap with " + w + " snares", seed=1)
            for w in ("laid-back", "laid back")]
    assert _drums(a)["backbeat"] == _drums(b)["backbeat"] == "late"
    assert _notes(a, "keys") == _notes(b, "keys") and a["tempo"] == b["tempo"]
```

### C6. The unused-word warning misreports matched styles and loses repeated instructions
- Severity: medium
- Where: logic-pro/agent-harness/cli_anything/logic_pro/core/song.py:342-343,363-365,514-516
- Evidence: Matching uses slugged phrases but removal compares whole tokens to single components. “trap with modern R&B drums” selects Modern R&B then warns that R&B was not followed. “trap with boom-bap drums” likewise warns about boom-bap. Conversely “trap with busy hats and a busy bass” drops both occurrences of busy, so only bass survives. Remove the matched occurrence instead of filtering the entire word list by membership.
- Test: In `test_brief_controls.py`:

```python
def test_only_matched_words_consumed(monkeypatch):
    b = _brief(monkeypatch, "trap with modern R&B drums and busy hats and a busy bass", seed=1)
    assert _drums(b)["style"] == "Modern R&B"
    assert "R&B" not in b["brief"]["unused_words"]
    assert b["brief"]["unused_words"].count("busy") == 1
```

### Round 2 — cases found while re-checking d5150b2

### C7. A separately named Drummer style containing the genre produces a false warning
- Severity: medium
- Where: logic-pro/agent-harness/cli_anything/logic_pro/core/song.py:343-348
- Evidence: The new style cleanup assumes that matching genre text means the genre consumed part of the style. In “trap with electro trap drums” the first trap is the genre and the second is part of the style. Electro Trap is selected correctly, but only “electro” is removed, leaving a `not followed ...: trap` warning. I also reproduced this with “pop with indie pop drums”, “r&b with modern r&b drums” and “hip hop with modern hip hop drums”. Distinguish the actual phrase occurrences when deciding whether they overlap.
- Test: In `test_brief_controls.py`:

```python
def test_separate_genre_and_style(monkeypatch):
    b = _brief(monkeypatch, "trap with electro trap drums", seed=1)
    assert _drums(b)["style"] == "Electro Trap"
    assert not any(w.startswith("not followed") for w in b["warnings"])
```

### C8. Busy hats invert the promised accent after a quiet eighth in a lift
- Severity: medium
- Where: logic-pro/agent-harness/cli_anything/logic_pro/core/song.py:779-787
- Evidence: The cap floors added hats at 50 even when the preceding eighth is quieter. The new C4 tests only exercise quiet sections, which discard ghosts. On the built-in R&B hook the hat at 0.5 has velocity 44 and the added hat at 0.75 has velocity 50, contradicting the stated softer intervening hits. With `_brief(monkeypatch, "rnb programmed busy hats", seed=1)` the first hook still has 42 then 46 after swing and humanization. Check the final accent as well as grid coverage.
- Test: In `test_brief_controls.py`:

```python
def test_busy_hook_preserves_eighth_accent():
    src = song.drum_bar("rnb", 0, False)
    hats = {n.start: n.velocity for n in song.hat_density(src, "busy", True)
            if n.pitch in song.HAT_PITCHES}
    assert hats[0.75] < hats[0.5]
```

## Response (Claude)

### Round 1 — fixes in the commit after 9a6864e

Codex's six tests were added as written; each failed at c1ce77e and passes after.
- Unit tier: 955 passed, 90 deselected. The unit tier shrank by 16 because the Apple-pattern
  oracle moved to the library tier (C2).
- Library tier: 43 passed.

**Logic re-run.** C1, C3 and C4 touch verify or the notes, so Late Pocket was rebuilt in Logic
(same spec; the old build went to the Trash).
- Verify is green on all 6 tracks, with `kick`, `snare`, `hat` and `tom` on the drums.
- Hook hats: 129 hits, all 16 steps of each bar, velocity 60-127, median 76.
- Verse bar 6: all 16 hat steps.
- No bar has a second clap in its last beat.
- Claps: 91 backbeat claps with no kick or snare within 120 ms before. In the 600-2500 Hz band
  they cross 30 % of their peak 22.9 ms after the grid. The 20 ms shift is measured here with
  the clap's attack on top. The earlier full-band onset method now finds the busy 8th hat on the
  same beat first.
- Hook rises +1.16 / +1.17 dB, peak -7.17 dBFS.
- Crash count 3 -> 3. MP3 re-made.

### C1: fixed
- Test: `test_analysis.py::TestDrumChecks::test_unjudged_pad_cannot_prove_hat` (failed before,
  passes after).
- Change:
  - `analysis.check_drums` groups every note it does not judge as `other`: a GM note outside
    `DRUM_CLASSES`, or a pad named perc, snap, bass or noise. Those notes are still not graded.
  - A hat or cymbal hit layered with `other` is not a solo hit, the same as one layered with a
    kick or snare. If no solo hit is left, the check is inconclusive and the reason names it.
  - This applies to General MIDI kits too: an unjudged GM note (e.g. 54, 58) now also takes a hat
    out of the solo set.
- Logic: the Late Pocket rebuild still passes `hat` (Snap 58 and Sublevel 55 play there).

### C2: fixed
- Test: `test_analysis.py::TestStems::test_verify_end_to_end_with_fake_logic`, with Codex's
  assertion that the catalogue path is under `tmp_path` (failed before, passes after).
- Change: a new autouse fixture, `conftest.py::isolated_harness_home`.
  - **Home.** Every test that is not `gui`, not `library` and not in `test_full_e2e.py` gets
    `CLI_ANYTHING_LOGIC_PRO_HOME=<tmp_path>/harness-home`. `CLI_ANYTHING_LOGIC_PRO_CATALOG` is
    removed. Tests that set their own home still win.
  - **Guard.** `catalog.default_sources` raises "unit test reached the real sound library". It
    failed 21 unit tests that had been reading the real library or catalogue all along:
    - 16 `test_patterns.py::TestLogicOracle` cases resolve Apple's patterns from the installed
      library. The class is now marked `library`.
    - `test_unknown_pattern_fails_before_any_ax` now fakes `resolve_pattern`.
    - `test_core.py::test_doctor_json` now fakes `library_status`.
    - Two `test_layers.py::TestBriefLayers` tests and
      `test_song.py::TestSoundingShift::test_shifted_bass_...` reached `drummer.default_kit`;
      they now fake it, as `TestSeed` does.
  - Before the guard, one of these silently began building a catalogue of the real library in
    the temp home: the unit tier went from 16 s to minutes. With the guard it fails in under a
    second.

### C3: fixed
- Test: `test_brief_controls.py::TestReviewRound1::test_early_does_not_duplicate_fill` (failed
  before: 5 hits, starting at 78.9533; passes after: 4).
- Change:
  - In `part_notes`, `move_backbeat` now runs after `fill_bar`.
  - `move_backbeat(..., until=3.0)` in a fill bar moves only beat 2; beat 4 belongs to the fill.
- Logic: in the rebuild, no bar's last beat holds more than 1 clap (the fill's claps are snare 38
  there). Late was already four hits.

### C4: fixed
- Test: `test_brief_controls.py::TestReviewRound1::test_busy_completes_grid[rnb]` and `[house]`.
  Both failed before: rnb was missing 0.5, 1.5, 2.5 and 3.5; house had no 0, 0.25, 1, 2 or 3.
  Both pass after. The test also asserts the accent: every hat between the 8ths is softer than
  the softest 8th.
- Change: `hat_density("busy")` now fills every 16th step.
  - A missing 8th gets the bar's median hat velocity (`VEL["x"]` when the bar has no hats).
  - Every hat between the 8ths is capped at 60 % of the 8th before it, never below `GHOST_MAX`.
    The bar's first 16th uses the median as its reference.
- Logic: see above. Hook and verse bars carry all 16 steps.

### C5: fixed
- Test: `test_brief_controls.py::TestReviewRound1::test_snare_spelling_preserves_song` (failed
  before, passes after). It also checks that "laid-back trap" on its own still gives chill.
- Change: `brief` runs `_drum_feel` before `emotion.find`, so the feel phrase's words are taken
  first. A standalone "laid-back" stays an emotion word.
- Logic: none (brief only).

### C6: fixed
- Test: `test_brief_controls.py::TestReviewRound1::test_only_matched_words_consumed` (failed
  before, passes after). It also covers "trap with boom-bap drums" giving no `not followed`
  warning.
- Change:
  - A new helper, `_remove_phrase(words, phrase)`, removes the first run of words whose slug
    spells the phrase, once.
  - `_drum_feel` uses it, so a second "busy" stays.
  - `_drum_choice` uses it for the style, minus whatever part of the name the genre already took:
    `parse_brief` now records `genre_words`, so "modern hip hop" consumes "modern" and the genre
    "hip hop".
- Logic: none (brief only).

### Round 2 — fixes in the commit after e20645d

Codex's tests were added as written in `test_brief_controls.py::TestReviewRound2`. C7's test is
parametrized over Codex's four briefs. C8 has two tests:
- `test_busy_hook_preserves_eighth_accent`, as given;
- `test_busy_accent_survives_swing_and_humanize`: every hat between the 8ths in the first hook of
  "rnb programmed busy hats" is under the 8th before it, on the final notes.

All 6 failed at d5150b2 and pass after. Unit tier: 961 passed, 90 deselected.

### C7: fixed
- Test: `test_brief_controls.py::TestReviewRound2::test_separate_genre_and_style` × 4
  ("trap with electro trap drums", "pop with indie pop drums", "r&b with modern r&b drums",
  "hip hop with modern hip hop drums"). Each failed before with a `not followed` warning and
  passes after.
- Change: `_drum_choice` first tries to remove the style's whole name from the leftover words.
  - If the whole name is there, it was its own phrase and goes in one piece.
  - Only when it is not there (the genre took part of it, as in "modern hip hop") is the part the
    genre did not take removed.
- Logic: none (brief only).

### C8: fixed
- Test: `test_busy_hook_preserves_eighth_accent` and `test_busy_accent_survives_swing_and_humanize`.
  Both failed before: 50 after 44 at the `hat_density` level, and 46 after 42 on the final notes.
  Both pass after.
- Change:
  - **Cap.** A hat between the 8ths is capped at
    `min(max(GHOST_MAX, 60 % of the 8th before), that 8th - BUSY_ACCENT_GAP)`, never below 1.
  - **Gap.** `BUSY_ACCENT_GAP = 2 * DRUM_HUMANIZE_VEL + 1 = 13`. The drums' ±6 jitter, now the
    named constant `DRUM_HUMANIZE_VEL` that `part_notes` uses, cannot turn the accent round.
- Logic: Late Pocket rebuilt again.
  - Verify is green on all 6 tracks (drums: kick, snare, hat, tom).
  - In the whole song's drum MIDI, 514 hats sit between 8ths. None is at or above the 8th
    before it.
  - Hook hats: 129, velocity 60-127, median 76.
  - Hook rises +1.16 / +1.17 dB, peak -7.17 dBFS. Crash count 3 -> 3. MP3 re-made.

## Re-check (Codex)

### Round 1 — d5150b2

45 focused offline tests passed, including the six regressions. Claude's Late Pocket rebuild and audio measurements are unverified: needs Logic.

- **C1: agree.** The ungraded pad stays in the hit group as `other`. The synthetic Snap-only audio now yields an inconclusive hat check.
- **C2: agree.** The autouse unit fixture redirects the home, clears the catalogue override and guards the library lookup. The fake verification test passed with the temporary catalogue assertion.
- **C3: agree.** Applying the fill before moving the backbeat and excluding beat four preserves the four fill hits in the early-clap test.
- **C4: agree.** Missing eighths and sixteenths are now inserted in both tested verse grids, including the first house hat. C8 concerns the relative velocities in lifts.
- **C5: agree.** Consuming the drum phrase before emotion selection preserves keys and tempo across spellings, and standalone “laid-back” still sets chill.
- **C6: agree.** The original R&B, boom-bap and repeated busy cases pass. C7 covers the separate genre and style occurrences introduced by the new genre subtraction.

C7 and C8 need a response in round 2.

### Round 2 — bdec2bf

- **C7: agree.** Removing the complete style first fixes the four repeated-genre cases. I also checked Tech House and Pop Rock, standalone “modern hip hop”, and a repeated “busy” outside the hat instruction. The unsupported bass direction still appears in the warning.
- **C8: agree.** The new velocity cap leaves room for the seeded jitter on the R&B grid. I checked the final swung hook notes across 100 seeds with the same score. All 6,200 intervening hats were quieter than the preceding eighth.

51 focused offline tests passed, including the round 1 and round 2 regressions. Claude's Late Pocket rebuild and audio measurements are unverified: needs Logic. C1–C8 are resolved. No new findings.

## Outcome (user)

_Only for findings still disputed after two rounds._
