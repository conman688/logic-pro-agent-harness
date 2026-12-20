# cli-anything-logic-pro — Test Plan & Results

## Part 1 — Test Plan

### Test Inventory

| File | Planned | Needs |
|------|---------|-------|
| `test_core.py` | ~60 unit tests planned (117 implemented) | Nothing (no Logic, no osascript; subprocess is mocked) |
| `test_full_e2e.py` | ~12 E2E tests planned (15 implemented) | Logic Pro installed (hard dependency); Automation permission; Accessibility for the GUI class |

Permission tiers, from what the probe of Logic Pro 11.2.2 showed:

| Tier | macOS permission | Operations |
|------|------------------|-----------|
| 0 | none | `midi create/inspect`, `audio inspect`, `session *`, `project info` (bundle metadata) |
| 1 | Automation (Apple Events → Logic Pro) | `project new/open/save/close/list`, `midi import --new-project` |
| 2 | Accessibility (System Events GUI scripting) | `transport *`, `track add/select`, `midi import` (into current), `midi export`, `audio import/bounce` |

Logic Pro missing → E2E tests **fail** (HARNESS rule: no graceful degradation for the
real software). A missing macOS *permission* → the affected class **skips** with the
exact System Settings fix in the skip reason, because a test cannot grant TCC
permissions itself.

### Unit Test Plan (`test_core.py`)

- **`core/session.py`** (~12): defaults; persist + reload; undo/redo round trip;
  redo cleared by a new change; 50-level cap; deep-copy isolation of snapshots;
  unknown field rejected; invalid transport rejected; empty undo/redo raise;
  corrupt session file is moved aside (no data loss); history labels; reset is undoable.
- **`core/midi.py`** (~16): note names (C4=60, `middle_c="C3"` → C3=60, sharps,
  flats, numbers, range errors); chord symbols (triads, sevenths, bad quality);
  sequence grammar (durations, velocity, rests, chords, bad tokens, empty);
  file output (`MThd`/`MTrk` magic bytes, tempo and meter round trip, note count,
  duration, byte-for-byte determinism, overwrite guard, extension guard);
  seed file carries tempo + meter + a program change; inspect rejects non-SMF.
- **`utils/macos_bridge.py`** (~14): `osascript -` receives the script on stdin;
  error mapping (-1719, -25211, 1002 → PermissionError with Accessibility fix;
  -1743 → PermissionError with Automation fix; -1712 → TimeoutError; -1728 →
  MenuItemNotFoundError; other → AppleScriptError); AppleScript quoting;
  `send_shortcut` modifiers/repeat/validation; `trigger_menu` script shape and
  "available items" diagnostics; `check_environment` readiness flags.
- **`core/transport.py`** (~5): play/stop/toggle/record state; goto normalisation and
  key sequence; a PermissionError leaves session state untouched.
- **`core/tracks.py`** (~4): add uses the verified Track-menu strings; rename flow;
  bad kind; select key-press arithmetic.
- **`core/project.py`** (~5): `MetaData.plist` parsing from a synthetic bundle;
  missing metadata error; document-list parsing; realpath matching
  (`/tmp` vs `/private/tmp`).
- **`core/audio.py`** (~4): WAV/AIFF/CAF/unknown header sniffing; import rejects non-audio.
- **CLI (Click `CliRunner`)** (~8): `--help`; `--json` at root and after the
  subcommand; `midi create/inspect` JSON; `session undo/redo` via CLI;
  permission failure → exit 3 + JSON error; missing file → exit 1 + JSON error;
  `doctor --json`.

### E2E Test Plan (`test_full_e2e.py`)

All CLI calls go through `_resolve_cli("cli-anything-logic-pro")` (installed command,
no `cwd`), with `CLI_ANYTHING_LOGIC_PRO_HOME` pointed at a temp dir so the user's
session is untouched.

- **Real files, no app**: `midi create` multi-track via subprocess → verify magic
  bytes, re-parse with `mido`, check tempo/meter/notes/duration.
- **Logic installed**: `doctor --json` reports `logic_installed: true` and a version.
- **Tier 1 (real Logic, Automation)**: projects are built *by Logic* and verified from
  the `MetaData.plist` Logic writes.
- **Tier 2 (real Logic, Accessibility)**: transport, track creation, MIDI export and
  bounce; bounce output verified by header and non-silent RMS, and (1.6) the bounce
  dialog's settings read back and matched by the rendered file.

### Realistic Workflow Scenarios

1. **Songwriter sketch → project**
   - *Simulates*: an agent turning a chord progression into a Logic session.
   - *Operations*: `midi create` (chords + bass, 92 BPM) → `midi import --new-project`
     → `project save X.logicx` → `project info` → `project close`.
   - *Verified*: bundle exists; Logic's `BeatsPerMinute` = 92; `NumberOfTracks` = 2;
     `LastSavedFrom` starts with "Logic Pro"; live document path = saved path.
2. **Blank project with a house tempo/meter**
   - *Simulates*: starting a 6/8 cue at 134 BPM.
   - *Operations*: `project new X --tempo 134 --time-signature 6/8`.
   - *Verified*: Logic's metadata = 134 BPM, 6/8; `verified: true`.
3. **Arrange and print a mix** (Accessibility)
   - *Simulates*: add a track, play/stop, bounce a stereo mix.
   - *Operations*: project from MIDI → `track add instrument` → `transport play/stop`
     → `project save` → `audio bounce out.wav`.
   - *Verified*: `NumberOfTracks` grows by 1; bounce writes exactly one 24-bit WAV
     (no MP3), normalize off, RMS above silence.
4. **Round-trip MIDI** (Accessibility)
   - *Operations*: project from MIDI → `midi export --scope all`.
   - *Verified*: exported file starts with `MThd` and has notes.
5. **Deterministic bounce** (Accessibility, 1.6)
   - *Simulates*: printing a quiet piano part at 16-bit / 48 kHz for delivery.
   - *Operations*: project from MIDI (velocity 40) → `audio bounce --normalize on --end 3`
     (control) → `audio bounce mix.wav --bit-depth 16 --sample-rate 48000 --end 3` →
     `audio inspect` → `audio stems`.
   - *Verified*: read-back settings = Uncompressed only, WAV, 16-bit, 48 kHz, normalize off,
     range 1-3; the folder holds only `mix.wav`; `audio inspect` header 2 ch / 48 kHz /
     16-bit int, 4.0 s; peak below −3 dBFS and within 1 dB of the stem's peak, while the
     normalized control peaks above −0.5 dBFS; the metronome click was off for the render
     and is restored afterwards.


---

## Part 2: Test Results

**Run:** 2026-11-21, macOS 15.0.1, Python 3.14.7, pytest 9.2.0, **Logic Pro 11.2.2**
(Automation ✓, Accessibility ✓), installed command
`/Library/Frameworks/Python.framework/Versions/3.14/bin/cli-anything-logic-pro`.

```
CLI_ANYTHING_FORCE_INSTALLED=1 python3 -m pytest cli_anything/logic_pro/tests/ -v -s
[_resolve_cli] Using installed command: /Library/Frameworks/Python.framework/Versions/3.14/bin/cli-anything-logic-pro
[doctor] {"logic_version": "11.2.2", "logic_running": true, "automation_ok": true, "accessibility_ok": true}
======================= 132 passed in 213.29s (0:03:33) ========================
```

### Summary

| Suite | Tests | Passed | Time |
|---|---|---|---|
| `test_core.py` (unit, no Logic) | 117 | 117 | 0.24 s |
| `test_full_e2e.py` (installed CLI + real Logic Pro) | 15 | 15 | ~213 s |
| **Total** | **132** | **132 (100%)** | 3 min 33 s |

### Artifacts printed by the E2E run (verified by Logic's own output)

- `progression.mid`, 218 bytes: `MThd` + 3×`MTrk`, 92 BPM, 16 notes, 5.217 s.
- `cue_134.logicx`: Logic's `MetaData.plist` reads 134 BPM, 6/8, `LastSavedFrom` "Logic Pro 11.2.2 (6387)".
- `sketch_project.logicx`, built by Logic from MIDI: 2 tracks, 92 BPM.
- `exported.mid`: Logic's File > Export output, starts with `MThd`, has notes.
- `bounce.wav`, 1,060,336 bytes: Logic's render, 2 ch / 44.1 kHz / 24-bit / 4.000 s,
  peak −0.89 dBFS, RMS −22.2 dBFS, not silent (Logic also wrote `bounce.mp3` per its bounce settings).

### Full `-v` listing

```
cli_anything/logic_pro/tests/test_core.py::TestSession::test_defaults PASSED [  0%]
cli_anything/logic_pro/tests/test_core.py::TestSession::test_update_persists_and_reloads PASSED [  1%]
cli_anything/logic_pro/tests/test_core.py::TestSession::test_undo_redo_round_trip PASSED [  2%]
cli_anything/logic_pro/tests/test_core.py::TestSession::test_new_change_clears_redo PASSED [  3%]
cli_anything/logic_pro/tests/test_core.py::TestSession::test_undo_depth_capped_at_50 PASSED [  4%]
cli_anything/logic_pro/tests/test_core.py::TestSession::test_snapshots_are_deep_copies PASSED [  5%]
cli_anything/logic_pro/tests/test_core.py::TestSession::test_unknown_field_rejected PASSED [  5%]
cli_anything/logic_pro/tests/test_core.py::TestSession::test_invalid_transport_rejected PASSED [  6%]
cli_anything/logic_pro/tests/test_core.py::TestSession::test_empty_undo_raises PASSED [  7%]
cli_anything/logic_pro/tests/test_core.py::TestSession::test_corrupt_file_moved_aside PASSED [  8%]
cli_anything/logic_pro/tests/test_core.py::TestSession::test_reset_is_undoable PASSED [  9%]
cli_anything/logic_pro/tests/test_core.py::TestSession::test_saved_file_is_valid_json PASSED [ 10%]
cli_anything/logic_pro/tests/test_core.py::TestMidiNotes::test_scientific[C4-60] PASSED [ 11%]
cli_anything/logic_pro/tests/test_core.py::TestMidiNotes::test_scientific[A4-69] PASSED [ 11%]
cli_anything/logic_pro/tests/test_core.py::TestMidiNotes::test_scientific[C#4-61] PASSED [ 12%]
cli_anything/logic_pro/tests/test_core.py::TestMidiNotes::test_scientific[Db4-61] PASSED [ 13%]
cli_anything/logic_pro/tests/test_core.py::TestMidiNotes::test_scientific[B3-59] PASSED [ 14%]
cli_anything/logic_pro/tests/test_core.py::TestMidiNotes::test_scientific[C-1-0] PASSED [ 15%]
cli_anything/logic_pro/tests/test_core.py::TestMidiNotes::test_scientific[G9-127] PASSED [ 16%]
cli_anything/logic_pro/tests/test_core.py::TestMidiNotes::test_scientific[60-60] PASSED [ 17%]
cli_anything/logic_pro/tests/test_core.py::TestMidiNotes::test_scientific[0-0] PASSED [ 17%]
cli_anything/logic_pro/tests/test_core.py::TestMidiNotes::test_logic_naming PASSED [ 18%]
cli_anything/logic_pro/tests/test_core.py::TestMidiNotes::test_invalid[H4] PASSED [ 19%]
cli_anything/logic_pro/tests/test_core.py::TestMidiNotes::test_invalid[C] PASSED [ 20%]
cli_anything/logic_pro/tests/test_core.py::TestMidiNotes::test_invalid[G#9] PASSED [ 21%]
cli_anything/logic_pro/tests/test_core.py::TestMidiNotes::test_invalid[128] PASSED [ 22%]
cli_anything/logic_pro/tests/test_core.py::TestMidiNotes::test_invalid[C4.5] PASSED [ 23%]
cli_anything/logic_pro/tests/test_core.py::TestMidiNotes::test_invalid[] PASSED [ 23%]
cli_anything/logic_pro/tests/test_core.py::TestMidiNotes::test_bad_middle_c PASSED [ 24%]
cli_anything/logic_pro/tests/test_core.py::TestMidiNotes::test_chords PASSED [ 25%]
cli_anything/logic_pro/tests/test_core.py::TestMidiNotes::test_parse_sequence PASSED [ 26%]
cli_anything/logic_pro/tests/test_core.py::TestMidiNotes::test_parse_errors[C4:0] PASSED [ 27%]
cli_anything/logic_pro/tests/test_core.py::TestMidiNotes::test_parse_errors[C4:1:0] PASSED [ 28%]
cli_anything/logic_pro/tests/test_core.py::TestMidiNotes::test_parse_errors[C4:1:200] PASSED [ 29%]
cli_anything/logic_pro/tests/test_core.py::TestMidiNotes::test_parse_errors[C4:x] PASSED [ 29%]
cli_anything/logic_pro/tests/test_core.py::TestMidiNotes::test_parse_errors[C4:1:2:3] PASSED [ 30%]
cli_anything/logic_pro/tests/test_core.py::TestMidiNotes::test_parse_errors[   ] PASSED [ 31%]
cli_anything/logic_pro/tests/test_core.py::TestMidiFile::test_create_writes_valid_smf PASSED [ 32%]
cli_anything/logic_pro/tests/test_core.py::TestMidiFile::test_note_off_before_note_on_at_same_tick PASSED [ 33%]
cli_anything/logic_pro/tests/test_core.py::TestMidiFile::test_deterministic_bytes PASSED [ 34%]
cli_anything/logic_pro/tests/test_core.py::TestMidiFile::test_overwrite_guard PASSED [ 35%]
cli_anything/logic_pro/tests/test_core.py::TestMidiFile::test_extension_and_tempo_guards PASSED [ 35%]
cli_anything/logic_pro/tests/test_core.py::TestMidiFile::test_seed_has_tempo_meter_and_channel_event PASSED [ 36%]
cli_anything/logic_pro/tests/test_core.py::TestMidiFile::test_inspect_rejects_non_midi PASSED [ 37%]
cli_anything/logic_pro/tests/test_core.py::TestBridge::test_script_goes_to_stdin PASSED [ 38%]
cli_anything/logic_pro/tests/test_core.py::TestBridge::test_accessibility_errors[execution error: System Events got an error: osascript is not allowed assistive access. (-1719)] PASSED [ 39%]
cli_anything/logic_pro/tests/test_core.py::TestBridge::test_accessibility_errors[execution error: System Events got an error: osascript is not allowed to send keystrokes. (1002)] PASSED [ 40%]
cli_anything/logic_pro/tests/test_core.py::TestBridge::test_accessibility_errors[execution error: The operation couldn't be completed. (-25211)] PASSED [ 41%]
cli_anything/logic_pro/tests/test_core.py::TestBridge::test_automation_error PASSED [ 41%]
cli_anything/logic_pro/tests/test_core.py::TestBridge::test_other_errors[-1712-TimeoutError] PASSED [ 42%]
cli_anything/logic_pro/tests/test_core.py::TestBridge::test_other_errors[-1728-MenuItemNotFoundError] PASSED [ 43%]
cli_anything/logic_pro/tests/test_core.py::TestBridge::test_other_errors[-2753-AppleScriptError] PASSED [ 44%]
cli_anything/logic_pro/tests/test_core.py::TestBridge::test_subprocess_timeout PASSED [ 45%]
cli_anything/logic_pro/tests/test_core.py::TestBridge::test_as_quote PASSED [ 46%]
cli_anything/logic_pro/tests/test_core.py::TestBridge::test_send_shortcut_script PASSED [ 47%]
cli_anything/logic_pro/tests/test_core.py::TestBridge::test_send_shortcut_validation[kwargs0] PASSED [ 47%]
cli_anything/logic_pro/tests/test_core.py::TestBridge::test_send_shortcut_validation[kwargs1] PASSED [ 48%]
cli_anything/logic_pro/tests/test_core.py::TestBridge::test_send_shortcut_validation[kwargs2] PASSED [ 49%]
cli_anything/logic_pro/tests/test_core.py::TestBridge::test_trigger_menu_script PASSED [ 50%]
cli_anything/logic_pro/tests/test_core.py::TestBridge::test_answer_alert_script PASSED [ 51%]
cli_anything/logic_pro/tests/test_core.py::TestBridge::test_parse_track_headers PASSED [ 52%]
cli_anything/logic_pro/tests/test_core.py::TestBridge::test_benign_alert_is_dismissed PASSED [ 52%]
cli_anything/logic_pro/tests/test_core.py::TestBridge::test_unknown_alert_raises PASSED [ 53%]
cli_anything/logic_pro/tests/test_core.py::TestBridge::test_click_refuses_offscreen_track PASSED [ 54%]
cli_anything/logic_pro/tests/test_core.py::TestBridge::test_click_targets_icon_area PASSED [ 55%]
cli_anything/logic_pro/tests/test_core.py::TestBridge::test_disabled_menu_code PASSED [ 56%]
cli_anything/logic_pro/tests/test_core.py::TestBridge::test_find_new_files_preference_order PASSED [ 57%]
cli_anything/logic_pro/tests/test_core.py::TestBridge::test_trigger_menu_not_found_lists_items PASSED [ 58%]
cli_anything/logic_pro/tests/test_core.py::TestBridge::test_check_environment_flags PASSED [ 58%]
cli_anything/logic_pro/tests/test_core.py::TestBridge::test_find_logic_missing PASSED [ 59%]
cli_anything/logic_pro/tests/test_core.py::TestTransport::test_state_changes PASSED [ 60%]
cli_anything/logic_pro/tests/test_core.py::TestTransport::test_normalize_position[9-9 1 1 1] PASSED [ 61%]
cli_anything/logic_pro/tests/test_core.py::TestTransport::test_normalize_position[9.3-9 3 1 1] PASSED [ 62%]
cli_anything/logic_pro/tests/test_core.py::TestTransport::test_normalize_position[2 2 2 2-2 2 2 2] PASSED [ 63%]
cli_anything/logic_pro/tests/test_core.py::TestTransport::test_bad_position[0] PASSED [ 64%]
cli_anything/logic_pro/tests/test_core.py::TestTransport::test_bad_position[a] PASSED [ 64%]
cli_anything/logic_pro/tests/test_core.py::TestTransport::test_bad_position[1 1 1 1 1] PASSED [ 65%]
cli_anything/logic_pro/tests/test_core.py::TestTransport::test_bad_position[-2] PASSED [ 66%]
cli_anything/logic_pro/tests/test_core.py::TestTransport::test_goto_key_sequence_and_readback PASSED [ 67%]
cli_anything/logic_pro/tests/test_core.py::TestTransport::test_goto_reports_clamping PASSED [ 68%]
cli_anything/logic_pro/tests/test_core.py::TestTransport::test_parse_position_fields PASSED [ 69%]
cli_anything/logic_pro/tests/test_core.py::TestTransport::test_permission_error_leaves_state PASSED [ 70%]
cli_anything/logic_pro/tests/test_core.py::TestTracks::test_add_selects_creates_and_renames PASSED [ 70%]
cli_anything/logic_pro/tests/test_core.py::TestTracks::test_add_many_named PASSED [ 71%]
cli_anything/logic_pro/tests/test_core.py::TestTracks::test_rename_mismatch_is_reported PASSED [ 72%]
cli_anything/logic_pro/tests/test_core.py::TestTracks::test_no_tracks_is_loud PASSED [ 73%]
cli_anything/logic_pro/tests/test_core.py::TestTracks::test_bad_kind PASSED [ 74%]
cli_anything/logic_pro/tests/test_core.py::TestTracks::test_select_clicks_header PASSED [ 75%]
cli_anything/logic_pro/tests/test_core.py::TestTracks::test_list_reports_live_tracks PASSED [ 76%]
cli_anything/logic_pro/tests/test_core.py::TestProject::test_read_metadata PASSED [ 76%]
cli_anything/logic_pro/tests/test_core.py::TestProject::test_missing_metadata PASSED [ 77%]
cli_anything/logic_pro/tests/test_core.py::TestProject::test_list_documents_parsing PASSED [ 78%]
cli_anything/logic_pro/tests/test_core.py::TestProject::test_list_documents_never_launches PASSED [ 79%]
cli_anything/logic_pro/tests/test_core.py::TestProject::test_find_document_realpath PASSED [ 80%]
cli_anything/logic_pro/tests/test_core.py::TestProject::test_new_refuses_existing PASSED [ 81%]
cli_anything/logic_pro/tests/test_core.py::TestAudio::test_sniff_wav PASSED [ 82%]
cli_anything/logic_pro/tests/test_core.py::TestAudio::test_analyze_wav_levels[2] PASSED [ 82%]
cli_anything/logic_pro/tests/test_core.py::TestAudio::test_analyze_wav_levels[3] PASSED [ 83%]
cli_anything/logic_pro/tests/test_core.py::TestAudio::test_analyze_silence PASSED [ 84%]
cli_anything/logic_pro/tests/test_core.py::TestAudio::test_sniff_headers[FORM\x00\x00\x00\x10AIFF-aiff] PASSED [ 85%]
cli_anything/logic_pro/tests/test_core.py::TestAudio::test_sniff_headers[FORM\x00\x00\x00\x10AIFC-aifc] PASSED [ 86%]
cli_anything/logic_pro/tests/test_core.py::TestAudio::test_sniff_headers[caff\x00\x01\x00\x00-caf] PASSED [ 87%]
cli_anything/logic_pro/tests/test_core.py::TestAudio::test_sniff_headers[ID3\x04-mp3] PASSED [ 88%]
cli_anything/logic_pro/tests/test_core.py::TestAudio::test_sniff_headers[hello world!-None] PASSED [ 88%]
cli_anything/logic_pro/tests/test_core.py::TestAudio::test_import_rejects_non_audio PASSED [ 89%]
cli_anything/logic_pro/tests/test_core.py::TestAudio::test_import_creates_audio_track_when_needed PASSED [ 90%]
cli_anything/logic_pro/tests/test_core.py::TestAudio::test_import_retries_when_press_is_silent PASSED [ 91%]
cli_anything/logic_pro/tests/test_core.py::TestAudio::test_fill_file_panel_never_types_without_panel PASSED [ 92%]
cli_anything/logic_pro/tests/test_core.py::TestAudio::test_bounce_refuses_existing_stem PASSED [ 93%]
cli_anything/logic_pro/tests/test_core.py::TestCLI::test_help PASSED     [ 94%]
cli_anything/logic_pro/tests/test_core.py::TestCLI::test_midi_create_and_inspect_json PASSED [ 94%]
cli_anything/logic_pro/tests/test_core.py::TestCLI::test_session_undo_redo_via_cli PASSED [ 95%]
cli_anything/logic_pro/tests/test_core.py::TestCLI::test_permission_error_exit_3 PASSED [ 96%]
cli_anything/logic_pro/tests/test_core.py::TestCLI::test_missing_file_exit_1 PASSED [ 97%]
cli_anything/logic_pro/tests/test_core.py::TestCLI::test_empty_undo_is_clean_error PASSED [ 98%]
cli_anything/logic_pro/tests/test_core.py::TestCLI::test_doctor_json PASSED [ 99%]
cli_anything/logic_pro/tests/test_core.py::TestCLI::test_audio_inspect PASSED [100%]
============================= 117 passed in 0.24s ==============================

# test_full_e2e.py (from the CLI_ANYTHING_FORCE_INSTALLED=1 -v -s run; 132 passed, 0 failed overall)
cli_anything/logic_pro/tests/test_full_e2e.py::TestCLISubprocess::test_help PASSED
cli_anything/logic_pro/tests/test_full_e2e.py::TestCLISubprocess::test_midi_create_real_file PASSED
cli_anything/logic_pro/tests/test_full_e2e.py::TestCLISubprocess::test_session_round_trip PASSED
cli_anything/logic_pro/tests/test_full_e2e.py::TestCLISubprocess::test_doctor_reports_logic PASSED
cli_anything/logic_pro/tests/test_full_e2e.py::TestLogicProjectE2E::test_new_project_tempo_and_meter PASSED
cli_anything/logic_pro/tests/test_full_e2e.py::TestLogicProjectE2E::test_midi_sketch_to_saved_project PASSED
cli_anything/logic_pro/tests/test_full_e2e.py::TestLogicProjectE2E::test_open_is_idempotent PASSED
cli_anything/logic_pro/tests/test_full_e2e.py::TestLogicGUIE2E::test_transport_goto_reads_back PASSED
cli_anything/logic_pro/tests/test_full_e2e.py::TestLogicGUIE2E::test_track_rename_lands_in_project_data PASSED
cli_anything/logic_pro/tests/test_full_e2e.py::TestLogicGUIE2E::test_midi_import_into_current_project PASSED
cli_anything/logic_pro/tests/test_full_e2e.py::TestLogicGUIE2E::test_audio_import_registers_file PASSED
cli_anything/logic_pro/tests/test_full_e2e.py::TestLogicGUIE2E::test_transport_play_stop PASSED
cli_anything/logic_pro/tests/test_full_e2e.py::TestLogicGUIE2E::test_track_add_persists_in_project PASSED
cli_anything/logic_pro/tests/test_full_e2e.py::TestLogicGUIE2E::test_midi_export PASSED
cli_anything/logic_pro/tests/test_full_e2e.py::TestLogicGUIE2E::test_bounce_renders_audio PASSED
```

### Coverage notes and known gaps

- **Not covered by E2E:** `transport record` (would arm and record from an input),
  `track add external-midi`, `midi export --scope selection`, AIFF/CAF bounce formats
  (depend on the user's bounce-dialog settings), `project new` while a *modified*
  project is open (Logic would prompt to save).
- Play/stop state cannot be read back from Logic; the session tracks the last
  command. Playhead **position** is read back (Go To Position window).
- The suite runs inside the user's Logic: it opens, saves and closes projects in temp
  dirs, posts real mouse clicks on track headers, and leaves empty
  `~/Music/Logic/Untitled N.logicx` undo stubs (created by Logic for every
  MIDI-as-new-project).
- **Logic crashed 3 times during development** (crash reports 19:00, 19:20, 19:25).
  Two were AppKit menu-tracking crashes caused by opening Logic's menus via AX, and one
  was an audio-thread use-after-free during rapid close→open. Mitigations are in
  `LOGIC.md` §4: never open menus via AX, settle after close. **No crash in the final
  two full runs.**
- Development history (honest record): earlier runs failed on real Logic behaviour
  that the unit tests could not reveal: rest-only seed MIDI ignored, disabled menu
  items accepting presses silently, lost Tracks-area key focus, the
  "No input source selected!" alert swallowing input, the MIDI tempo prompt, the
  "Import" panel button name. Each was fixed in the harness, not by weakening a test.

### Addendum: `--drums` (2026-11-21)

Added `midi create --drums` (GM channel 10). +2 unit tests (`test_drum_track_on_channel_10`,
`test_drums_only_and_errors`): `test_core.py` now **119 passed in 0.28 s**. Verified against Logic by building
"First Light (Full)": Logic assigned its SoCal kit to the drum track and bounced 41.739 s of 24-bit WAV
(normalized peak 0 dBFS, a single full-scale sample, so no clipping; RMS -20.0 dBFS). The full E2E suite was not re-run
for this change.

### Addendum: per-track programs, `--drum-kit`, close-before-open (2026-11-21)

+3 unit tests (`test_track_programs_and_drum_kit`, `test_close_open_documents_refuses_unsaved`,
`test_close_open_documents_closes_saved`): `test_core.py` **122 passed in 0.26 s**. Verified against Logic by building
"Late Night Cipher" (EP/Pulse Bass/Flute Solo/Drum Synth Kit as requested). The full E2E suite was not re-run for these changes.

### Addendum: layered drum tracks (2026-11-21)

808 (Drum Synth Kit) proved to play snare/hat notes as pitched kicks. **Correction:** the first follow-up check
(HF over the intro) was invalid because the flute hook also enters at bar 3; an isolated per-kit probe then showed
Tough Kit is kick-only too (0 % >5 kHz) and only SoCal/Retro Rock are full kits (hats 87 % / 80 % >5 kHz). `--drums/--drum-kit/--drum-name` are now repeatable. +1 unit test
(`test_layered_drum_tracks`): `test_core.py` **123 passed**. Final "Late Night Cipher" uses one SoCal kit:
drums-only stem snare 1.8 dB under kick, hats on 28/28 off-beats; full mix snare crack +15.8 dB vs 120 ms earlier,
hats >8 kHz +73 dB vs the keys-only intro.
The full E2E suite was not re-run for this change.

### Phase 0.1: per-part audibility verifier (2026-11-21)

New: `core/analysis.py` (numpy FFT checks), `audio stems`, `audio verify [--midi] [--strict]` (exit 4),
`audio analyze`. New unit file `test_analysis.py` (20 tests, synthetic audio): a *kick-only kit* rendered from
the same MIDI must fail snare + hat; a real kit must pass; wrong-pitch tones and drum noise must fail pitch;
legato without attacks must pass; layered crash is reported `passed: null` (inconclusive). New real-Logic E2E
`TestVerifyE2E` (2 tests): Tough Kit beat fails `audio verify --strict` with exit 4 and snare+hat failures;
SoCal beat passes.

First full run: 159/160. `test_transport_goto_reads_back` failed on a race: the Go To Position window from
the move was still closing when the readback reopened it. Fixed (wait for the window to close), +1 unit test,
goto E2E re-run 3/3 passing. **Final full run: 161 passed in 265.82 s (0:04:25)**: 144 unit (test_core 124 +
test_analysis 20) + 17 real-Logic E2E. No new Logic crash report (latest still 19:25:59).

### Phase C1: sound catalogue (2026-12-07)

New: `core/catalog.py`, `sounds index|search|info|stats`, `launch` command (cold start + launch-popup handling),
`doctor` library check. New unit file `test_catalog.py` (21 tests, synthetic mini-library: kit typing + pad maps,
completeness from Logic cache and FileChecks, Session Player genre inheritance, tags, genre aliases + parent fallback,
key/bpm/kind filters, one-shot/web-loop exclusion, auto-rebuild, CLI JSON). New launch/alert unit tests in test_core.
New real-library E2E `TestCatalogReal` (6 tests): coverage counts; trap 808 kits complete; 15 G-minor hip hop loops
cross-checked against their own CAF metadata; Boom Bap Session Player -> Dusty Fingers @ 86 with kick/snare/hat pads;
Lo-Fi Cassette flagged incomplete and its missing sample confirmed absent on disk.

**Full run: 191 passed in 305.99 s (0:05:05)**: 168 unit + 23 real-Logic/real-library E2E.

### Phase C2: load a kit or patch by name (2026-12-07)

New: `core/library.py`, `sounds load ITEM [--track N] [--allow-incomplete]` (Library pane, all AX), locked-screen
detection (`screen_locked`, `ScreenLockedError`), automatic removal of file-less `Untitled N.logicx` shells on close.
New unit file `test_library.py` (11 tests, fake Library pane): exact-name row chosen over kit pieces, hidden pane shown,
wrong track type, duplicate rows, no selected track, load timeout, incomplete kits, non-track sounds, ambiguous names,
huge result lists. New unit tests: `TestScreenLock` (6), empty-shell removal (1). New real-Logic E2E `TestSoundLoadE2E`
(2 tests): Tough Kit beat + `sounds load "Dusty Fingers" --track 2` passes `audio verify --strict`; an Audio/ patch on
an instrument track is refused, then "Byte Bass" loads.

**Full run: 211 passed in 385.15 s (0:06:25)**. No `Untitled*.logicx` left in `~/Music/Logic`; no Logic crash report.

### Phase C3: Apple Loops in songs (2026-12-07)

New: `core/loops.py`, `sounds place LOOP --bar N [--track N] [--as-midi [--patch P] [--transpose N]]`,
`audio import --track/--bar` with region read-back (`bridge.logic_regions()`), `midi create --key`,
`audio verify --key` with per-loop checks (region on its bar, onsets on the grid, chroma key share).
File panels are confirmed by AX-pressing their button (a blind Return was lost in the Apple Loops folder).
New `conftest.py`: unit tests fail if they call `osascript` (two import tests used to drive real Logic).
New unit file `test_loops.py` (47 tests, fakes only): CAF chunk/SMF extraction, SMPTE-meta stripping with
running status, loop windows past tick 0, anchors/trim/transpose/drum refusal, region parsing, panel
confirmation and cancel-on-timeout, import onto a chosen track and its refusal, `place_loop` audio/MIDI
paths and argument refusals, patch choice, save-as migration, synthetic loop checks (pass; beat-late,
not stretched, wrong key, silent fail), verify track mapping, `smf_key`, CLI help.
New real-Logic E2E `TestLoopsE2E` (2 tests, 90 BPM G-minor 8-bar song; `~/Music/Logic` checked unchanged):

- audio loop "Cop Show Clav 04" at bar 5: `--track 1` (instrument) refused with no track created; then a new
  audio track, region bars 5-7, no warnings; `audio verify --strict --key "G minor"` passes (offset +3 ms,
  67 % of 21 attacks found, key share 0.76, best G minor); `--key "F# major"` control exits 4.
- MIDI loop "Right Vibe Wah Clav 01" `--as-midi` at bar 5: region bars 5-9, patch "Throaty Clavinet"
  (category match); verify passes (offset −1 ms, 76 % of 25 notes found, G-minor share 0.79, best D minor 0.80).

Controls measured on the real stems: the same audio shifted ¼, ½ and 1 beat measures +165/+334/+665 ms and fails.

**Full run: 260 passed in 564.04 s (0:09:24)** (233 unit + 27 E2E). `~/Music/Logic` unchanged; no Logic crash report.

### Phase 1.6: deterministic bounces (2026-12-07)

New: `audio bounce OUT [--format wav|aiff|caf] [--bit-depth 8|16|24|32] [--sample-rate HZ]
[--normalize off|on|overload-only] [--mp3] [--start BAR] [--end BAR]`. The bounce dialog is read, only
differing controls are changed over AX (destination checkboxes, File Type / Bit Depth / Sample Rate /
Normalize pop-ups, range sliders, Add to Project / Add to Music off), read back, and cancelled on any
mismatch. `bridge.choose_popup_item` / `set_checkbox` / `metronome_click`; `audio.audio_header` (WAV/AIFF/CAF
header incl. 32-bit float) in `audio inspect`. Found while proving the done criterion: **Logic printed the
metronome click into every bounce** (about −0.9 dBFS per beat). `audio bounce` now switches the Control
Bar's Metronome Click off for the render and restores it.
New unit tests (54, fakes only): dialog parsing/summary, change planning (MP3 untick, every label, sample-rate
labels, range encoding incl. 3/4 learning and order, invalid range), readback check, request validation,
AX-only step scripts, bounce flow (settings reported, mismatch cancels before the save panel, header
mismatch warns, MP3 pair, metronome off/restore incl. on failure, missing button, stuck button), header
parser (int/float WAV, AIFF, CAF, compressed CAF), pop-up/checkbox/metronome scripts, CLI pass-through.
New real-Logic E2E `TestBounceSettingsE2E::test_one_wav_at_requested_format_not_normalized`: velocity-40
piano, normalized control peaks −0.10 dBFS; then one `mix.wav` only, read-back settings Uncompressed /
WAV / 16-bit / 48 kHz / Off / range 1-3, `audio inspect` header 2 ch 48 kHz 16-bit int, 4.0 s, peak
−21.86 dBFS vs stem −21.87 dBFS, metronome restored. `test_bounce_renders_audio` now also asserts a
single 24-bit WAV, normalize off.
Crash budget: 20 consecutive real bounces cycling every pop-up (WAV/AIFF/CAF, 16/24/32-bit float,
44.1/48/96 kHz, all normalize modes, `--mp3`, `--end`): 20/20 matched, no Logic crash report.

**Full run: 315 passed in 643.80 s (0:10:43)** (287 unit + 28 E2E). `~/Music/Logic` unchanged; no Logic crash report.

### Phase C4: Step Sequencer patterns, groove, progressions (2026-12-08, offline part)

New: `core/patterns.py` (parse/render Logic `.pattern` files, swing, humanize, ghost notes, key moves
with Krumhansl–Schmuckler key estimation), `core/theory.py` (Roman numerals, key estimation,
progression bank for 19 genres), `midi create --pattern/--bars/--swing/--humanize/--humanize-velocity/
--ghost-notes/--seed/--probability`, Roman-numeral chords in `--notes` (`@i @VI @V7`, needs `--key`),
`midi pattern`, `midi progressions`, `midi inspect` → `swing_16th` per track, `audio verify` swing check
for swung drum tracks (`analysis.check_swing`, full-band + >5 kHz onsets, latency removed).
`build_midi` now writes tracks from placed `Note`s (one writer for sequences and patterns).

New unit tests (64): `test_patterns.py` (60): synthetic `.pattern` files pin the decoding (pitch
fallback step → row, 32.32 rates incl. per-step, defaults, offsets, independent row loops, start index,
tie hold/legato, repeats, reverse/ping-pong, empty rows), seeded probability, swing math/stored/override/
row grid/range, scale snap, nearest-way transposition, parallel-mode mapping, key estimation for
scale-less patterns, drums never move, groove helpers (swing, humanize bounds/reproducibility, ghost
notes), `measure_swing`, Roman numerals (15 cases + errors), progression bank resolves to playable
chords in all 24 keys, `midi create` with patterns (track kinds, names, lengths, key move, measured
swing 56 → 55.83, byte-identical reruns), CLI; real factory files (skip without Logic): all 202 parse and
render in E minor, Deep Dembow Beat grid, 808 Bass Machine 01 → G2 in G minor. `test_analysis.py` (4):
swing survives a synthetic render with 6 ms latency, a straightened render of 62 % MIDI fails, straight
MIDI is not checked, `swing_from_times`.

**Unit run: 351 passed in 2.6 s.** Not run yet (Mac screen locked):
`TestPatternE2E::test_dembow_round_trips_and_swing_is_audible` (create → open in Logic → `midi export`
identical notes → `audio verify --strict` incl. the swing check).

---

### 2026-12-09: session 7 (autonomous), Logic 12.4 regression run and test tiers

**Run:** macOS 15.8.3, Python 3.14.7, pytest 9.2.0, **Logic Pro 12.4 (6707)** (Automation ✓,
Accessibility ✓), installed command.

```
CLI_ANYTHING_FORCE_INSTALLED=1 python3 -m pytest cli_anything/logic_pro/tests -v -s --durations=50
[doctor] {"logic_version": "12.4", "logic_running": true, "automation_ok": true, "accessibility_ok": true}
================= 397 passed, 2 warnings in 681.47s (0:11:21) ==================
```

| Tier | Command | Tests | Time |
|---|---|---|---|
| unit | `python3 -m pytest cli_anything/logic_pro/tests -m "not gui and not library"` | 368 (+3 CLI subprocess) | ~2.6 s (35 s while Logic was busy) |
| smoke | `CLI_ANYTHING_FORCE_INSTALLED=1 python3 -m pytest cli_anything/logic_pro/tests -m smoke -v -s` | 7 | **2 min 8 s** (budget 5 min, enforced in `conftest.py`) |
| one milestone | `… -m c4` (or `core`, `verify`, `bounce`, `c1`, `c2`, `c3`, `mix`, `sends`, `fx`) | 1-8 | 0.5-6 min (`sends`: 2 min 18 s, `fx`: 2 min) |
| C6 while working | `… -m c6_quick` (boom-bap, trap, reggaeton: DMD stack kit, 808 two octaves down, Dembow load); after a fix `… -m c6 --lf` re-runs only the genres that failed | 3 | ~15 min |
| C6 done | `… -m c6` or `… --all-genres` (all 10 genres; when song code changes, and before a release) | 10 | ~40-60 min |
| per change | `python3 -m cli_anything.logic_pro.tests.pick` prints the unit command and the `-m` markers the changed files need (vs `main`, plus uncommitted edits); shared code (session, project, bridge, CLI, audio) or an unknown file → full suite | varies | ~5-15 min |
| full | `CLI_ANYTHING_FORCE_INSTALLED=1 python3 -m pytest cli_anything/logic_pro/tests -v -s` | 397 (368 unit + 29 E2E) | 11 min 21 s |

Smoke tier: `test_doctor_reports_logic`, `test_new_project_tempo_and_meter`,
`test_midi_import_into_current_project`, `test_track_add_persists_in_project`,
`test_bounce_renders_audio`, `test_full_kit_passes`, `test_patch_for_wrong_track_type_is_refused`.
Markers live in `pytest.ini` (`--strict-markers`); `test_every_real_logic_test_is_tiered` fails if an
E2E test has no `gui`/`library` marker. `TestLogicGUIE2E` shares one project across its 8 tests.
Slowest steps: `TestCatalogReal` setup 165 s (catalogue build: the 12.4 library bundle is on a USB
ExFAT drive), `TestLoopsE2E` 92 s and 66 s, `TestBounceSettingsE2E` 49 s.
A `-m c6` / `-m c6_quick` run ends with a "C6 step times" table (`tests/timings.py`, from each
genre's `report.json`): seconds per step kind, largest first, per-genre totals and failed steps.
Shorten long runs where that table says the time goes.

**Failures found on 12.4 and fixed** (first full run: 241 passed, 7 failed, 5 errors; second: 382
passed, 5 failed): Logic blocking minutes on a patch with missing samples (MIDI channel-2 default
"Epic Cloud Formation") → program change on every melodic track, `LogicBusyError`, import waits;
`File > Import > Audio File…` AX press ignored → ⇧⌘I fallback; Library pane lists the bundle's
patches → catalogue reads `Logic Pro Library.bundle` + V11 loop index, bundle-aware completeness,
Session Player map resolved by name; `sounds load` waits for the Tracks window; Pulse Bass an octave
down → `octave_shift`; `--as-midi` picks a plain patch. Details: `LOGIC.md` hazard 13 and §5.

New unit tests (17): tier markers and the smoke budget (2), program change on every melodic track and
on MIDI loops (2), `LogicBusyError` detection and waiting (3), audio-import key fallback (1, +1
updated), Tracks-window wait (1), catalogue env override, both drum layouts, bundle sample matching,
bundle discovery from the V11 index (4), octave-shifted patches incl. a fifth-off control (3),
plain-patch choice for MIDI loops (1).

C4 live (in the full run): `TestPatternE2E::test_dembow_round_trips_and_swing_is_audible` **passed**:
Logic's export has the same notes; swing MIDI 55.83 % → audio 56.24 %.

**D0 (same session):** `test_mcu.py` 17 unit tests (protocol split/handshake/LCD/levels, a fake Logic
behind a fake port for read/set/mute, port-gap timing, CLI negative dB). E2E
`TestSurfaceE2E::test_fader_minus_6_db_is_6_db_quieter_in_the_bounce` (`-m d0`, marked `slow`) passed in
78 s: strips `StdGrn, SimFou, St Out, Master`; mix RMS −22.41 → −28.40 dBFS (−5.99 dB).
Unit tier after D0: **385 passed** in 2.7 s. Smoke tier after D0: **7 passed in 2 min 27 s**.

**C5 (same session):** `test_genres.py` 13 unit tests (resolution against a fake catalogue: incomplete,
missing and non-instrument candidates refused; loops, patterns, Session Players, stats, progressions;
shipped profiles load, aliases, coherence; CLI). Real library: `TestGenresReal` 2 passed (2.4 s; trap
lists only complete items whose bundles/files exist; all 10 genres `ok`). Logic: `TestGenreSoundsE2E`
passed in 43 s (Trap Heat kick/snare/hat + 808 Bass notes audible, `--strict`).
Unit tier after C5: **398 passed** in 2.7 s. Smoke tier after C5: **7 passed in 2 min 7 s**.

**2.1 (same session):** 4 unit tests (position words → quarter beats in 4/4 and 6/8, lengths from
positions). E2E `TestRegionsE2E` (`-m readback`) 2 passed in 94 s (4/4 and 6/8). Unit tier: 402 passed.

**2.2 (same session):** 4 unit tests (move onto a track, bar only, bad track, overlap refused before
cutting, unselected region never cut). E2E `TestPlacementE2E` (`-m placement`, `slow`) passed in 79 s.
Unit tier: 406 passed.

**2.2 soak (session 8, 2026-12-09):** `-m placement` 10 times in a row: 10/10 passed (61-65 s each);
no new Logic crash report after any run.

**D4 (session 9, 2026-12-09): `project explain` / `project diff`.** `test_projectdata.py`: 23 unit
tests. Four real 12.4 saves are kept gzipped in `fixtures/d4` (A base; B region on track 2 at bar 3;
D the same at bar 5; E 808 Bass on track 2): tracks, channel strips, regions, notes, the diffs
"region moved 3 1 -> 5 1" and "patch Studio Grand -> 808 Bass". Synthetic ProjectData covers odd-length
names, plug-in kinds and presets, 6/8 positions, truncation and a missing arrange folder.
The decoder was checked offline on all 33 saved projects on this Mac (no failures) and against
`project regions` (AX) for B, D and E (identical). E2E `TestExplainDiffE2E` (`-m d4`, `slow`):
**1 passed in 117 s**. It covers a live snapshot of an unsaved placement (the document stays
modified), file explain = AX readback, `diff B D` = moved region, and `diff D` against the unsaved
808 Bass load = patch change only. No new crash report. Unit + library tier: 443 passed. Smoke
tier: 7 passed in 2 min 5 s.
Full suite before the D4 commit: **468 passed in 17 min 20 s** (slowest: `TestCatalogReal` setup 160 s,
`TestExplainDiffE2E` 112 s); no new crash report; `~/Music/Logic` unchanged.

**C6 (session 10, 2026-12-09, in progress): `song brief` / `song build`.** `test_song.py`: brief
parsing, spec validation, part templates (every groove has kick, backbeat and solo hats; fills;
bass range; voice leading; swing; reproducible render), sounding-shift transpose, loop key check on
synthetic audio, `song build` against a `FakeLogic` (sound fallback order, faders mapped to strips by
visible order incl. a closed-stack track 28, bounce range, report.json on failure), stack collapse,
range-slider stepping, late bounce dialog cancelled, crash-notice cleanup in `launch`;
`TestBriefReal` (`library`): a brief for each of the 10 genres. E2E `TestSongE2E` (`-m c6`, `slow`,
10 genres, one `song build --length short --close` each): first run **0/10** before the fixes listed
in ROADMAP session 10 (38 min; ended in crash report 3, hazard 15). Run 2 (all 10, 38 min):
3/10; run 3 (`-m c6 --lf`, 21 min): **7/7**, so 10/10 over two runs. New tests from run 2's failures:
`xcorr_offset` (exact lag, stretched copy rejected), a loop at its own tempo matched by its audio,
`TestLoopChecksReal` (`library`: exact copies of the 3 failing real loops pass), a bright FM bass two
octaves down named, the header click left of a stack's disclosure triangle, `tests/timings.py`.
Unit tier: **488 passed**; unit + library: 509. Smoke: 7 passed in 2 min 12 s. **Full suite (2026-12-09): 544 tests**, 522 passed in the first run (41 min); its 22 failures were Logic's stale *Bounce/Export* menu flags after a key-command session (LOGIC.md hazard 16) and passed after a relaunch (`--lf`, 40 min), the last after `TestLoopsE2E` was updated to the audio match.

**Final runs (same session):** run 4 stopped after 3 failures (a late Go-to-Folder sheet kept an old
path, so `midi export` wrote nothing; the open panel then blocked the next import; `sounds load` saw
no Tracks window for > 30 s). Fixed (`fill_file_panel` waits for the sheet; every project open waits
for the Tracks window over AX). **Run 5: 444 passed in 15 min 46 s** (408 unit + 36 E2E/library).
Slowest: `TestCatalogReal` setup 146 s, `TestLoopsE2E` 93 s / 64 s, `TestSurfaceE2E` 80 s,
`TestPlacementE2E` 58 s. Logic crash reports appeared at 03:44 and 03:45, during 2.2 development
(LOGIC.md hazard 14); none during runs 4 and 5.

### C4 Logic oracle (2026-12-10, session 12)

`test_patterns.py`: every rendering rule measured against Logic 12.4 has a unit test (q64 gate and
offset, pattern-level swing grid and first-hit-only swing, ties by index with silent disabled heads,
repeats over a tied span, ties over the region end, same-pitch cut per row, ping-pong repeating both
ends, sequence-level NextStepMode, snap ties up, raw-root-difference key moves, ScaleMode, no stored
scale = C major, scale Off not moved). `TestLogicOracle` diffs `render_pattern` against 14 stored
Logic exports (`fixtures/c4_oracle`, 12 C major + 2 A major): 14/14 exact. `TestStepSequencerInLogic`
(fakes): pattern region confirmed by readback, the ⌃⌥⇧⌘P hint, unknown names fail before any AX.
`test_analysis.py`: a 62 % render of 60 % MIDI fails (`SWING_TOL` 1.5).
Real Logic: `TestPatternOracleE2E` (`-m c4`, `slow`): A major project, `midi pattern-region` for
Running Wild Bass / Back Again / Lightly Swung at bars 1/5/9, one `midi export`, `midi pattern-diff`
**3/3 exact** in 63 s; `TestPatternE2E` passed in 33 s (swing 55.83 % → 55.89 %).
**Unit tier: 517 passed in 4.8 s. Smoke: 7 passed in 2 min 48 s.** No Logic crash report (count 3).

### D6 sections and transitions (2026-12-10, session 12)

`test_song.py::TestSections`: one marker per section in the SMF (numbered repeats), the build bar
before a lift (snare 8ths → 16ths, crescendo, no hats), lifts louder and wider (velocity, voicing
doubled), bass at half gate outside lifts with a half-beat floor, the cut before a drop,
`analysis.section_energy` on synthetic audio (rise passes, reversed fails). `TestBuild`: markers read
back from a (faked) MIDI export, energy reported; a missing marker or a flat hook makes `ok` false.
Real Logic: `TestSongE2E` (now also `-m d6`) asserts markers Intro/Verse/Hook/Outro read back and a
rise ≥ 1 dB into the hook: 10/10 genres on the final code (rises 1.09-4.36 dB; cinematic needed a
rerun: its Dark Drone Bass `notes` check is flaky with identical MIDI, see ROADMAP session 12). **Unit tier: 526 passed in 4.8 s.
Smoke: 7 passed in 2 min 14 s.** No Logic crash report (count 3).

### D3 Session Players (partial, 2026-12-10, session 12)

`test_session_players.py` (fakes): Session Player regions parse as kind `session_player` (Logic's
help text, measured); the sheet card buttons 5/6/7 for drummer/bass/keyboard; "Use Default Chord
Progression" switched off unless `--default-chords`; the Tracks window briefly missing after Create
is waited out; bad player names. Real Logic `TestSessionPlayerE2E` (`-m d3`): A minor chord project,
`track session-player bass --to-midi`, `midi export` (31 bass notes, A2: the Chord Track is empty),
`audio verify` passed; 4/4 runs after the two race fixes, ~51 s each.

**Full real-Logic suite (2026-12-10, end of session 12, after a Logic relaunch): 591 passed in
53 min 38 s.** No Logic crash report (count 3); `~/Music/Logic` unchanged.

### D3 Chord Track and players (2026-12-10, session 13)

`test_session_players.py`: Chord Track readback parsed from Logic's AX help (names, roots incl.
sharp/flat, quality, beats, the one-tick-early chord rounded to its bar); `chords-fill` sends
⌃⌥⇧⌘A then ⌃⌥⇧⌘Y, refuses a track with no selected MIDI region, resends Apply when the first one
comes too early, and times out with the key-command hint. `test_analysis.py`: pedalled notes count
as sounding (CC64 release), the melodic check hears them, "Drummer - …" tracks are drums, drum hits
within 30 ms group (a humanized hat 2 ms before its kick is not a solo hat). Real Logic
`TestSessionPlayerE2E` (`-m d3`, 3 tests, ~3 min): `track chords-fill` + `project chords` (Am F C G
at bars 1-4), Bass and Keyboard Players have each root in its bar, `audio verify` passes; the
Drummer track plays kick, snare, hat (and toms) by per-piece checks.

**Full real-Logic suite (2026-12-10, session 13): 604 passed in 55 min 44 s.** No Logic crash
report (count 3).

### D18 drum variety (2026-12-11)

`test_drums.py` (68, unit): the 30 measured Drummer styles; `add_session_player(style=…)` picks the
style in the sheet's popup before Create and reads it back, an unknown style is refused before any
menu; `drummer.from_midi` reads the "Drummer - <style>" track in beats; the cache round trip and its
miss (`song drummer` hint); 7 new grids; every grid (17) varies inside 4 bars, its hook has more hats
per bar than its verse, the grids' kick steps differ; a triplet roll (`t`); a fill on the last bar
of a section before a quiet one; the Drummer source drops ghosts and open hats in the verse, keeps
its own timing (no song swing) and changes between verse and hook; a pattern source loops its
bars; `drum_stats` shape and measured swing; `validate` sources and styles; `song brief` picks the
Drummer (Modern R&B for r&b, Neo Soul when named, Boom Bap for hip hop, a style for electronic),
"programmed" forces the grid, UK garage gets its grid; `song build` records an uncached Drummer
first and reuses a cached one, `report.drums`; CLI `song drums`, `track session-player --style`;
`TestSongBugs` (from the test songs): quiet sections play open hats closed; Deep Groove Synth Bass
written 12 up (sounds two octaves down).
`test_genres.py`: 16 profiles, aliases hip hop / electronic / UKG / dnb. `test_song.py`
`TestBriefReal` (library): all 16 genres brief and render; a Drummer part's first sound is its
style's kit.

Real Logic (`-m d18`, 81 s): `TestDrumSourcesE2E.test_drummer_track_with_a_style` (Trap: track
"Trap Heat", exported track "Drummer - Trap"), `test_song_drummer_records_a_style` (Neo Soul at
88 BPM: 126 notes, kick and snare classes, 8 bars, 39.7 s).

### D19 step 1: one connection, fast faders, several fx pairs (2026-12-11)

`test_mcu.py`: `test_one_session_sets_several_faders`, `test_faders_in_one_session_wait_only_for_logic`
(each fader after the first ≤ 1.5 s of bridge time; `FakeLogic` keeps a released fader's level text
live for 2.04 s, as measured), `test_several_params_in_one_opening` (one opening, no page shown
twice), `test_an_unknown_param_in_a_batch_turns_nothing`, `test_a_bad_value_in_a_batch_is_reported_and_the_rest_set`.
`test_song.py`: one `surface_session` for all of a build's faders. `test_mix.py` `TestFx.test_cli`:
`fx set 1 Pea1Ga -4 HiShGa -9` and a name without a value (exit 2). Real Logic `TestFxE2E` sets
`HiShGa -24 HiShF 1000` in one call (30.1 s).

Hazard 16 guard: `test_core.py` `TestStaleMenus` (6): keys refused with no document (the check runs
in the same script, before the key), bounce by the item's key equivalent, recovery before the
metronome moves, relaunch-reopen-retry once, unsaved changes never thrown away, a really disabled
item reported as before. `test_smoke_budget_counts_only_smoke_tests`: the budget sums only tests
marked smoke. Unit tier: **680 passed**. `-m "mix or fx or smoke"`: 9 passed (6 min 28 s). Full
suite: **744 passed** (65 min 8 s). No crash (count 3).

### 1.5 plug-ins (2026-12-11)

`test_mcu.py` `TestPluginParams` (33 tests): `FakeLogic` now models a plug-in's parameter pages
(Channel EQ with 42 named parameters on 6 pages, the last page aligned to the end; other plug-ins
10 at 0-100 %), `Page k/M` text (also late), Logic reopening the last page and an off-grid first
view, V-Pot turns with full names and values right-aligned to column 54 and covered cells blanked,
the channel view `PL`, the Select button (a second Select on a focused Aux leaves it) and the
measured push on an Aux that opens the selected track's plug-in. Tests: page and number parsing,
homing, empty slot, every page read once, gain exact, frequency to the nearest step and from far,
text values and full names, index on the last page, landing on a parameter page, connecting while
Logic shows one, an Aux opened through its own channel view, end of range, unknown parameter or
value put back and the pages left, other slot and strip. `test_mix.py` `TestFx` (3): add then set,
params on an Aux by name and the empty-slot error, CLI exit codes. `test_core.py`: a plug-in window
is closed, not reported as an alert. Real Logic `-m fx` `TestFxE2E` (115 s): Studio Grand, Channel EQ
on insert 4, high shelf 1 kHz −24 dB: 2-12 kHz −14.59 → −37.31 dB, 60-400 Hz 6.54 → 5.26 dB. Every
song bug (ROADMAP Progress log) has a unit test that failed before its fix. Unit tier: **668 passed**.
Full suite: **705 passed**, 27 failed in 48 min, all with "Logic has unsaved changes in
['shelf-life.logicx']" (the test song was still open after its last steps); with it closed the 27
re-ran **27 passed** (20 min 47 s). Total **732 passed**. No crash (count 3).

### 1.4 sends and buses (2026-12-10)

`test_mcu.py` `TestSendModel`/`TestSends`/`TestInserts` (20 tests): `FakeLogic` now models the
measured Send and Plug-in views (multichannel `S1`..`S8`/`P1`..`P8` and the channel views `SE`/`PL`,
toggled by each press; Cursor Up/Down slots; Send held → parameter labels, V-Pot 1/2 push → Dest/Level;
destination browse `--`, Output 1-2, Bus N with a push that commits and creates "Aux N" before St Out
for a new bus; a send knob of 0..128 ticks on a slightly different curve from the harness's model; the
level text without its unit when it does not fit; the plug-in browser at two ticks per entry; the new
plug-in's parameter page with the digits still `P1`; the ~2.1 s right-aligned "... parameter: -" text
after a mode change). Tests: the send curve and its inverse, dest parsing, reaching a slot through the
channel view, creating an Aux once (a second send to the bus creates none; an unchanged dest commits
nothing), moving down the list, closed-loop levels to −6/0/−20/+6/−40 dB with no closer tick, `-inf`,
"no send" errors, reading sends and inserts per view, a 12-strip scan with sends over banks that ends in
pan mode, inserting on an empty slot, refusing an occupied slot and unknown names. `test_mix.py`
`TestSends` (9): `mix send` by track number with `created_strips`, a second track on the same bus,
errors and ranges, `mix insert` by Aux name and by track number, sends/inserts in `mix status`, the CLI
(`--level -inf`, `--level 9` → exit 2). `test_song.py`: spelled-out accidentals in a brief ("E flat
major", "F sharp minor", "B-flat minor"). Real Logic `-m sends` `TestSendsE2E` (2 min 18 s): one
Studio Grand track (three notes, then rest), bounced bars 1-3 dry, then `mix send 1 --bus 1 --level 0`
(Logic created Aux 1; level read back 0.0 dB, tolerance 0.19) and `mix insert "Aux 1" ChromaVerb`
(read back `ChrVer`), bounced again: body RMS −27.00 → −21.09 dBFS (+5.9 dB), tail (note-off +0.25 to
+1.25 s) −74.04 → −58.00 dBFS (**+16.0 dB**); the test asserts that the tail gains ≥ 6 dB more than the
body. Same numbers on two runs.

Bus Ride song fixes (all failing first): `test_song.py` spelled-out accidentals; `test_mix.py`
`test_strips_that_are_not_tracks_are_marked` (`kind`, `aux_strips`; the fake has a patch Aux "LR/Lar"),
`test_send_to_a_bus_a_kit_uses_is_undone` (the fake's `hidden_buses`: a kit's Auxes that are not strips;
the send is put back to none or to its old bus), `test_remove_a_send`; `test_mcu.py`
`test_insert_a_long_name_on_a_late_strip` (the fake moves a long browsed name left to end at column 55).
Unit tier: **631 passed**; smoke **7 passed** (2 min 30 s). Later `-m "sends or mix or d0"`: mix and d0
passed, sends failed because Logic had installed a second Mackie Control on the port (LOGIC.md hazard 19);
not re-run since. No crash (count 3).

### 1.3 channel strips (2026-12-10)

`test_mix.py` (9 tests): track numbers to strips below a closed kit (track 28 = strip 4), unknown
track lists the numbers, `mix set` volume/pan/mute/solo on track 28 with readback, only the given
values change, nothing-to-set and pan-range errors, `mix status` joins tracks and St Out/Master,
CLI JSON, exit 4 when unverified, click's pan range. `test_mcu.py` `TestPan` (20): pan text parsing,
seven-segment digits, V-Pot messages, pan readback, closed-loop `set_pan` at 1/2/4 ticks per unit,
switching the V-Pots to pan mode, range, one-shot `surface pan` on strip 10. Real Logic `-m mix`
`TestMixE2E` (1 min 45 s): track 1 muted, track 2 −64 and −6 dB; L/R RMS centred [−32.86, −34.59],
after [−38.84, −240.0] dBFS. Unit tier: **598 passed**. Full suite on `main` before this branch:
**630 passed** (59 min 13 s).

### D0 banks (2026-12-10, session 15)

`test_mcu.py` (27 tests): `FakeLogic` now holds a strip list with a view offset that is clamped to
0..(total − 8), survives a reconnect and sends only changed strips; it also prints "Volume" over two
cells on touch without restoring, and right-aligns the last cell's level. New `TestBanks`: home from
a view left elsewhere, step to the end, silent steps between identical strips, `goto` strip 10 and
past-the-end/0 `LookupError`, `scan` with global numbers and levels, names surviving touches, an
empty view, and the one-shot fader/mute/status on strip 10. Real Logic `-m d0` (2 tests, 3 min 21 s):
`TestSurfaceE2E::test_banks_track_10_minus_6_db_in_the_bounce`: 10 raw-MIDI tracks (all `StdGrn`) +
St Out + Master read as strips 1-12; track 10 soloed and set to −6 dB over the surface; mix RMS
−33.06 → −39.05 dBFS (−5.99 dB). Unit tier: **554 passed**.

### Full suite after D18 (2026-12-11)

`main` 7f22efd: **825 passed, 6 failed** in 67 min, crash count 3. Fixes, each with a failing test
first:
- `TestGenresReal::test_every_starter_genre_resolves` still counted 10 genres; D18 made 16.
- trap, pop: the Drummer crashes on each 8-bar loop's downbeat, on the kick, so verify called the
  cymbal inconclusive. `song._drop_layered_crashes` drops a Drummer/pattern crash within 0.05 beat
  of a kick or snare; rides and lone crashes stay (`test_a_crash_on_a_kick_is_dropped_from_a_drummer_source`).
- cinematic: its toms sat in grid bar 4, always a fill or build bar, under the snare roll; moved to
  bar 2 (`test_grid_toms_never_sit_on_a_fill_or_build_snare`).
- house: Drummer Modern House blocks Logic while its kit loads; `add_session_player`'s wait for the
  new track now waits out `LogicBusyError` (`test_logic_busy_loading_the_new_kit_is_waited_out`).
Re-run: genres, trap, pop, cinematic, house passed. **rnb** still fails: bounce peak 0.0 dBFS
(Drummer Modern R&B, Slow Jam kit, drums −1 dB); parked to 1.7 loudness (headroom). Its first-run
failure ("Open File" window not found while placing a loop) did not repeat. Unit tier: **762 passed**.

### Test-time cuts (2026-12-11)

A plain full run now builds the 3 `c6_quick` genres instead of all 10: `conftest.py`
`pytest_collection_modifyitems` skips the other 7 unless `--all-genres`, `LOGIC_ALL_GENRES=1`, or a
`-m` that names `c6` itself. Measured on the first such run: 67 min -> 47 min. `tests/pick.py` maps the
changed files to markers (`mcu.py` → `d0 mix sends fx`, `song.py` → `c6_quick d18`, a genre YAML →
`c5 c6_quick`, docs or unit test files → unit only) and always adds `smoke` to a real-Logic run.
`test_pick.py` (18 tests). Collection probe: plain run 3 C6 builds run and 7 skip; `--all-genres` and
`-m c6` run 10; `-m c6_quick` runs 3. Unit tier (after the D18 suite fixes): **780 passed**.

### Song headroom and the first 3-genre full suite (2026-12-11)

`song build` sets St Out to −6 dB (`song.HEADROOM_DB`) in the same surface connection, after the
track faders and before the bounce; `mix.output_strip` finds it by LCD name.
`test_st_out_leaves_headroom_before_the_bounce`, `test_output_strip_is_found_by_name`. Real Logic
`--all-genres -k "rnb or cinematic"` (7 min 5 s): rnb peak −4.73 dBFS (was 0.0, clipped; so about
+1.3 before the cut), rms −27.37; cinematic −9.53 / −29.15; St Out read back −6.0; verify and the
hook rise (2.74, 3.86 dB) pass. Full suite on this branch: **847 passed, 7 skipped** (the non-quick
genres) in **46 min 48 s** (67 min with all 10), crash count 3. Unit tier: **782 passed**.

### D19 steps 2-5: kept AX path, faster stem settle, fx page cache, answer-based waits (2026-12-12)

No check dropped: every value is still read back and `verify` stays on.

- Unit (`test_speed.py`, plus `test_mcu.py` / `test_mix.py` cache tests): the Tracks header path
  is kept for the process and in `ax_paths.json`, checked on each read, searched again when it
  moved or the file is broken; stem export polls every 0.25 s once the expected count is there;
  the fx page map (`fx_pages.json`) jumps from the page Logic reopens on, checks the page's names
  first and falls back to the walk on any mismatch; push and Plug-in waits follow Logic's answer;
  a slot step keeps 0.3 s from the press; the push that opens the pages keeps 1.0 s; leaving the
  surface waits for the strip names (a trial without that wait was followed by hazard 19); header
  rows changing between the bulk reads are read again. Unit tier: **806 passed**. The `logic` fixture in `test_mix.py` now uses a temporary harness home (an
  earlier run had written a fake page map into the user's).
- Real Logic, marker `d19` (`TestSpeedE2E`): header read 1.28-1.34 s found, 0.24 s through the
  kept path, same rows; `fx set` Master Gain (page 6 of 6) uncached 34.2 s, cached 23.9 s
  (before D19 37.9 / 25.9 s; target 15 s not reached; LOGIC.md §6). After hazard 19 was fixed
  (one Mackie Control again): `-m "gui and (fx or sends or mix or d0 or d19)"` 6 passed, the
  timing bound then set to the measured numbers (cached ≤ 26 s and ≥ 8 s faster than uncached). `TestFxE2E`: two parameters in one call 24.1 s (32.7 s
  before), spectrum unchanged (2-12 kHz −14.59 → −37.31 dB).
- Shelf Life spec (`song build --no-bounce`): 143.4 → 109.5 s (target 80 s not reached; LOGIC.md
  §7). Test song **Quick Turn** (`~/Music/Logic/Quick-Turn/`, D minor, 88 BPM): 108.8 s plus a
  32.1 s bounce; verify, markers and St Out −6 dB pass; peak −7.2 dBFS.
- Full suite (before the slot-step minimum): **869 passed, 7 skipped, 1 failed** in 43 min 8 s;
  the failure was `TestFxE2E` stopping at `fx add` on slot 4 (its error text was lost; it passed
  alone and in the mixer tiers). Most likely cause: a slot read 0.1 s after the digits showed the
  previous slot's insert; the slot step now keeps the old 0.3 s minimum. Crash count 3 throughout.
- Full suite on the final code (after hazard 19 was fixed): **866 passed, 7 skipped, 1 failed** in
  43 min 10 s; cached `fx set` 24.0 s, uncached 36.0 s. The failure: the boom-bap song's header
  read hit a track added between its bulk reads ("Can't make item 3 of {…}", -1700). Fixed (list
  sizes compared, read again; 2 unit tests); the boom-bap song and the d19 header test then
  passed on real Logic. Unit tier **806 passed**. Crash count 3.

### D6 transitions: swells, risers, filter sweeps (2026-12-12)

Probes first (`dev/d6_probe/`, numbers in LOGIC.md "Transition effects"): six FX patches, CC11 /
CC74 / bend ramps, and CC74 on all 59 genre chord sounds (`cc74-probe3.json`).

- Unit, `test_song.py::TestTransitions` (15): transition points (lifts entered from a non-lift),
  swell 2 beats before each downbeat, riser held over the build with 16th-step CC11 0 → 127 and
  CC74 ramps, sweep chords with CC74 0 → the sound's home, a short section caps the build, fx play
  through the drop cut, `FX - ` names and CCs in the rendered SMF, `midi_note_onsets` spans/cc74, brief
  fx parts per genre (every genre's `transitions` known), validate, fx faders from `mix.fx`.
  `test_cc11_ramps_start_from_zero` (from the Rise Line bug). `test_analysis.py::TestFxChecks` (5):
  rising passes, flat fails `rise`, a CC74 ramp with no brightening fails `brightness`, silence fails,
  `analyze_stem` routes `FX - ` tracks. `test_mcu.py`: a level Logic prints late is not learned;
  `set_fader` retries once when the readback misses.
- Real Logic `-m c6_quick` (13 min 16 s): 3 passed. Boom-bap: swell rise 28.7 dB. Trap: swell 29.2,
  riser 12.8 dB / 2.6× brighter, sweep 26.1 dB / 2.09×. Reggaeton: 28.7; 14.3 / 2.72×; 22.5 / 1.89×.
  Hook rises 1.18, 1.13, 1.32 dB (≥ 1.0; thin, as before D6).
- Test song **Rise Line** (`~/Music/Logic/Rise-Line/`, deep house 124 F minor, 96 bars): two bugs, both
  fixed and in its `report.json` (riser CC11 started at 40: 4.8 dB, failed; one fader read −8.1 for
  −8.0). Rebuild: verify passed on all 6 tracks (swell 29.3 dB, riser 11.4 dB / 2.9×, sweep 24.3 dB /
  1.97×), drop rises 2.66 and 1.14 dB, bounce peak −8.52 dBFS.
- **Unit tier: 825 passed. Smoke: 7 passed in 2 min 6 s.** No Logic crash (count 3).

### Song seeds from the title (2026-12-12)

- Unit, `test_song.py::TestSeed` (9): the seed comes from the title, else the brief text, and is the
  same on every run; an explicit `--seed` wins; seed 1 gives the genre defaults (first key and
  progression, default tempo, first Drummer style and sounds, one loop search over the whole tempo
  range); seeds 1..40 reach several keys, progressions and tempos, every house Drummer style and all
  3 bass and chord sounds, with fallbacks kept; rnb reaches all 3 Drummer styles (the old
  `(seed-1)*3` index never left Modern R&B); key and chord sound vary independently; two titles make
  different songs; a seeded tempo searches loops within ±2 BPM first, then the whole range; a tempo
  in the brief is kept. `test_drums.py::TestBriefChoosesSource` and `TestSoundingShift` pin
  `seed=1`.
- Library tier (real catalogue, no Logic): 27 passed. Spot check over 4 genres × 5 titles: tempo,
  key, progression, drum style and sounds all vary within each genre.
- **Unit tier: 834 passed.** No Logic or E2E run (offline change).


### E1 emotion engine: harmony and voicing (2026-12-12)

- Unit, `test_emotion.py` (38):
  - Romans spell coloured chords (Imaj9, ii9 = m9, V9, V7sus4, i9, iadd9 = minor add 9, II7, iv6).
  - The new qualities have the right intervals.
  - `voice_lead`:
    - range and tones correct; 9th chords drop the 5th; common tones held (C to Am keeps 2);
    - I vi IV V moves ≤ 2 semitones a voice on average, top voice ≤ 3;
    - a 32-chord 9th cycle stays in range; `open` spans more than an octave and `close` at most one;
    - no 2nd under C4 (Am7 after an open G-voicing failed with the old semitone-only rule);
    - no semitone rub where another voicing fits (Cmaj7 was E G B C); deterministic.
  - Emotion bank: each of 11 emotions is complete and parses in its mode, never uses i VI III VII, tender emotions use 7th/9th/sus/6 chords, and aliases are unique.
  - `find` picks out the emotion word. `plan` picks the key in the emotion's mode (else the relative: C minor to Eb major, G major to E minor), keeps tempo in range (sad < euphoric for every seed), varies progressions by seed and rejects an unknown emotion.
- Unit, `test_song.py`:
  - `TestEmotionBrief` (8): an emotion word sets key, progression, tempo, voicing and `progression_why`, and leaves `unused_words`; aliases work; heartbroken r&b gives no bank warning (the bug); a key of the other mode keeps the genre's chords with a warning; a given tempo is kept; the loop is sought near the emotion's tempo first; no emotion adds no keys; validate checks `voicing` and `emotion`.
  - `TestVoicing` (3): chord parts are close by default, open past an octave, ≤ 4 voices.
- Library tier: real-catalogue briefs for all 16 genres pass with the new voicing (16 passed). Spot briefs: heartbroken r&b, nostalgic lo-fi, euphoric house, dark trap, dreamy pop, romantic r&b.
- **Unit tier: 883 passed.** No Logic run yet (offline); test songs need the Mac.

### H4 one rhythm section, step 1 (2026-12-15)

- Unit, `test_rhythm_section.py` (13), on a fake half-time Trap Drummer (snare on 3, flat hats
  121-127, a crash on the first kick): trap/boom-bap/rnb briefs set `rhythm_section`, trap's bass
  `follow: kick`, rnb's none, house neither; `validate` refuses another follow; `backbeats` finds
  3 in half time and 2/4 otherwise; late claps move the half-time snare (H3 only knew 2 and 4);
  the 808 starts only on kicks, ends RELEASE_BEATS before every backbeat, leaves the kick before
  the snare alone, covers <= 0.8 of the hook (High Ground: 0.95); a following bass's notes are
  unchanged by `rhythm_section`; hats have >= 3 levels, quarters over 8ths, 16ths under the 8th
  before after humanize; each lift opens with a crash (house: none); CC11 opens each 808 note and
  fades it to 0 at note-off (6 steps, falling); a bass that does not follow has no controls.
- Changed: `test_drums.py` `test_a_crash_on_a_kick_is_kept_from_a_drummer_source` (was dropped,
  D18; the roadmap keeps crashes and lets verify say inconclusive).
- **Unit tier: 974 passed; library tier: 43 passed.**
- Codex review round 1 (C1-C6), `TestReviewRound1`: a kick flam starts one 808; stops keep the
  source's full-voice/ghost class through scaling and jitter; one crash at a lift whose source
  has one; no bass in a section without drums; busy verse hats keep the accent after quiet
  scaling; a recurring downbeat snare is a backbeat. **Unit tier: 981 passed.**
- Round 2 (C8-C10), `TestReviewRound2`: a flam at exactly LAYER_BEATS is one 808 either way;
  soft busy hats (8ths at 26, and at 10 without a rhythm section) keep every 16th under its 8th
  (8ths raised to BUSY_EIGHTH_MIN = 18); an early downbeat snare at a drop stays on the drop's
  downbeat. **Unit tier: 986 passed.**
- Round 3 (C11), `TestReviewRound3`: soft busy hook hats keep quarter > 8th > 16th after the
  jitter (quarters raised to 8th + BUSY_ACCENT_GAP: 35, 18, 1). **Unit tier: 987 passed.**
- Logic: Let Go (hype trap, Trap Drummer on Trap Heat, 808 Bass) green; the 808 stem is silent
  at each of the 70 claps; hook hats 59-127 in 31 levels; a probe of five 808 patches (scratch
  project) for the CC11 fade.

### Beat drops (2026-12-15)

- Unit, `test_beat_drops.py`: trap, boom-bap and rnb briefs get `breaks`, house does not;
  validate wants a bool; two drops over 24 seeds (the first build stops at beat 3 or 4, the last
  lift's drop is a whole bar or a kick bar then a stop, both kinds seen), drums and bass silent
  after each cut; a lift between keeps its build; a drumless bridge is the second drop; every
  8th verse bar breaks as its kind says over 12 seeds, and the beat comes back the next bar; all
  three kinds by seed; an R&B bass drops with the drums; keys play through; no `breaks`, no
  change.
- Codex round 1, `TestBreaksReviewRound1` (C1, C2) and the hat-roll follow-up
  `TestRollsReviewFollowUp` (C6, C7), Codex's tests as written. **Unit tier: 1057 passed.**


- Unit, `TestHatRolls` in `test_rhythm_section.py` (34 with the seeds): trap briefs get
  `hat_rolls`, rnb and boom bap do not; validate wants a bool and `rhythm_section`; over 24 seeds
  every roll hit sits on the 1/32 or the triplet grid inside its 8th and the velocities rise or
  fall strictly after the jitter and a verse's scaling; the hook rolls more per bar than the
  verse; rolls move no kick, clap or 808 note; a roll's ramp starts from the 8th it follows; no
  roll without that 8th or room for the ramp; the source's rolls give way; hook rolls vary (seeds
  7, 12, 5359). `test_brief_controls` caught sparse hats rolling: they get none.
  **Unit tier: 1021 passed.**
- Self review, `TestHatRollsSelfReview`: swing 58 on a grid source keeps every roll evenly
  spaced; a swung source keeps its 16ths outside the rolls.
- Review round 1, `TestRollsReviewRound1` (Codex's tests for C1-C5): programmed rolls keep
  their grid at swing 60 and 75; a mixed trap brief keeps late 8ths; an early next quarter
  stays; a same-pitch lead ends by the first hit; a lead 0.01 late still rolls.
  **Unit tier: 1030 passed.**
- Logic: Fast Lane green; roll onsets measured in the drums stem (LOGIC.md "Hat rolls").

### H3 briefs that count (2026-12-15)

- Unit, `test_brief_controls.py` (14): drum feel words reach the drums part (`hats`, `backbeat`)
  and leave `unused_words`; Codex's three briefs at title High Ground give three different drum
  parts and the same bass and keys; "modern hip hop" is boom-bap with the Modern Hip Hop Drummer
  style and "boom bap" stays Boom Bap; a style from another genre is used and said in a warning;
  leftover non-filler words make one `not followed` warning; sparse hats are fewer and on the
  8ths; busy hats keep the verse 16ths and play them softer than the 8ths; a late or early
  backbeat moves every snare and clap on 2 and 4 by `BACKBEAT_MS` and nothing else; `validate`
  rejects unknown values.
- Real library: the three trap briefs render to three different MIDI files (md5 differ).
- Kit pad maps (found by the test song Late Pocket): `test_analysis.py` `test_a_kit_pad_map_names_each_note`
  (note 53 as Platinum Cuts' "Kick 2" passes, as GM's ride bell fails, as a "Crash" pad still
  fails a kick sound) and `test_pad_names_classify` (13 names); `test_catalog.py`
  `test_kit_pads_reads_a_kits_pad_map_and_never_builds`; `test_loops.py`
  `test_a_drum_track_is_judged_by_its_kits_pad_map` (`audio verify` passes the map for drum
  tracks only).
- **Unit tier: 965 passed; library tier: 27 passed.**
- Codex review round 1 (C1-C6): `test_unjudged_pad_cannot_prove_hat`; the fake-Logic verify test
  asserts the catalogue is under `tmp_path`; `TestReviewRound1` (early backbeat vs fill, busy
  hats complete the 16ths with accents, "laid-back snares" keeps the song, matched words consumed
  once). New autouse `conftest.py::isolated_harness_home`: unit tests run in a temp harness home
  and fail if they reach `catalog.default_sources` (the real library); `TestLogicOracle` is now
  `library`. **Unit tier: 955 passed; library tier: 43 passed.**

### Instrument words and variety (2026-12-16)

- Unit, `test_instrument_words.py` (14; "no strings" and "without guitar" keep them out): guitar/piano/strings/harp/bells words set their part;
  "hip hop" is boom bap; a missing layer is added; the asked sound's register and fallbacks;
  an uninstalled family warns; R&B chords reach guitar; Vibraphone <= 6 of 60 motifs, 6+
  different; layers vary by seed. `test_layers.py`: the three-layer test pins seed 1.
- In Logic: 13 sounds probed; Guitar Love and Piano Cypher, verify green.
- **Unit tier: 1121 passed.**

### Brief words choose the parts (2026-12-16)

- Unit, `test_brief_parts.py` (14): a tempo picks a genre that holds it, none gives R&B, the
  brief says which; no drums (the trap rhythm-section flags and `follow` go), several parts,
  renders without drums; five "drums alone" phrasings, the beat keeps its tempo and renders,
  "trap beat" stays a whole song. `test_song.py`: no genre now takes one instead of stopping.
- In Logic: No Drums and Drum Beat 120, verify green.
- **Unit tier: 1095 passed.**
### 808 glides (2026-12-16)

- Unit, `test_glides.py` (11): measured ranges; `Bend` written as pitchwheel before its note,
  out of range refused; slide-in values and ramp; no glide past the range, past a bar or
  between equal notes; octave slide down clamps to 8191; trap briefs glide on an 808 with room
  (fallbacks same range), none and a warning without one, `glides` needs `rhythm_section`; the
  hook hops an octave and its bends are `glide_bends`; no bends or hops without `glides`.
- In Logic: Slide Away, all 25 large glides heard in the 808 stem (cycle pitch).
- **Unit tier: 1092 passed.**

### Octave check (2026-12-16)

- Unit, `test_octave.py` (6): shift rounding; the cache in the harness home (the measured table
  wins); brief transposes a cached sound; build probes an unmeasured first sound and transposes,
  never a known sound or a part with its own `transpose`; a norm shift adds none. conftest stubs
  `octave.measure` (role norm) for fake-Logic builds.
- Unit, `test_analysis.py`: a part sounding under A0 fails (`sounding_note`); an 808 at C1 passes.
- E2E `-m octave` (`TestOctaveProbeE2E`): Agile Synth Bass measures -24, **1 passed** (39 s).
- **Unit tier: 1079 passed.**

### Ballad briefs (2026-12-16)

- Unit, `test_emotion.py::TestBallad` (3): "pop love ballad" is 70-74 BPM with `breaks: true` and
  no "not followed" for ballad over 20 seeds; an explicit tempo wins; "pop love song" unchanged.
- Test song Hold On To Me built and verified in Logic. **Unit tier: 1067 passed.**
- After the listen: `test_drums.py` Agile Synth Bass -24; `test_emotion.py` no three voices within
  a major 3rd (close may reach a 9th), `TestPopStaysInKey` (2); `TestVoicing.test_close_by_default`
  allows 14 semitones. Hold On To Me 2 built and verified. **Unit tier: 1071 passed.**

### Full suite after H3, H4 and beat drops; love-song keys (2026-12-15)

- Full suite on `main` 4156d84: **1138 passed, 2 failed, 7 skipped** in 45 min 52 s, no crash.
  c6_quick trap failed the `Dark Abyss` pad (sounds an octave down); c6_quick boom-bap read the
  H4 lift crash as inconclusive (it only plays with a kick). Both fixed; re-run below.
- Unit, `test_emotion.py::TestLoveSongKeys` (4): romantic avoids organs; the Stay Close brief and
  40 seeds of "r&b love song" play no organ; plain r&b briefs still reach Soul Organ.
- Unit, `test_layers.py`: `Dark Abyss` sounds -12.
- Unit, `test_analysis.py`: a crash layered with kicks passes on its ring (`ring_db`); a crash
  played by a kick fails; one with no kick/snare to compare stays inconclusive. The kick-only kit
  and CLI analyze tests now expect the cymbal judged (fail / pass) instead of inconclusive.
- **Unit tier: 1064 passed.**

### Full suite after H1, and H2 layers (2026-12-14)

- Full suite on `main` a2aeb13: **983 passed, 4 failed, 7 skipped** in 46 min 29 s. Two Session
  Player failures (float stems) are fixed; two c6_quick hook rises (+0.86 trap, +0.93 boom-bap)
  are open for H3/H4/H5.
- Unit, `test_layers.py` (12): the motif cell (2 bars, in key, 2-4 pitches, above the chords;
  seeds vary it; 2 on / 2 off in verses, every bar in hooks, the same cell every 2 bars); the
  counter (second bar of each pair, second half of the bar, in range, lands on the next chord);
  the pad (lifts only, whole bars, in range); Keys under C5 in verses and no octave double when
  layered, unchanged when not; each layer its own MIDI track; briefs add the three layers for
  `layers:` profiles, warn on a missing sound, and leave other genres alone.
- Unit, `test_analysis.py`: float WAV read, the stem wait holding a float file until it turns PCM,
  a slow-attack pad passing through the late window.
- `test_song.py::TestBriefReal` (library) expects each profile's layers.
- **Unit tier: 935 passed; library tier: 27 passed.**

### H1 quick musical fixes (2026-12-12)

- Unit, `test_emotion.py`:
  - `TestH1Chords` (17): `11` (no 3rd), `m11`, `13`, `m13`, `maj7#11` intervals; Roman slash
    inversions `V/3` (A minor: `E/G#`), `i7/7` (`Am7/G`), `I7/3`, `V7/7` (`G7/F`), `IV/5`; a slash
    bass sits just under the root (`E/G#` = G#3 E4 G#4 B4); a bad bass note fails; voicings ignore
    the slash bass and keep 3rd, 7th and colour (13ths and 11ths drop the root, the bass has it);
    the bass part walks the lament `i9 V/3 i7/7 VImaj7` (A, G#, G, F; no 5th over a slash bass).
  - `TestH1Banks` (15): `hype`, `turnt`, `energetic` find hype (not angry); `longing`, `yearning`
    find longing (not nostalgic); `chill`, `cruising` find chill; hype has `i bII i VII` and no
    progression of angry's; longing has `iv6` and the deceptive `IVmaj7 V7 iii7 vi7`; Copper Wire's
    `iiø7 V7 i9 VImaj7` moved from heartbroken to chill, heartbroken has the lament; romantic has
    the brief's two neo-soul progressions and keeps Slow Burn's; hopeful has a `maj7#11`.
  - `TestH1GenreBanks` (2): trap, boom bap, hip hop and r&b banks have no `i VI III VII`;
    boom-bap names no reggaeton pattern.
- Unit, `test_song.py`: `test_lifts_double_only_the_top_voice` (a lift adds one note per chord,
  an octave over the top voice), `test_pre_chorus_thins_the_low_end` (`pre` plays drums and keys).
  `test_patterns.py`: trap's first bank entry is now the two-chord `i VI`.
- **Unit tier: 920 passed.**
