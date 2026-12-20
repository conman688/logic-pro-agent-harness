"""The C6 step-time summary printed after a run that wrote song build reports."""

from __future__ import annotations

import json

from cli_anything.logic_pro.tests.timings import step_category, summarize_song_reports


def test_step_category_groups_per_song_names():
    assert step_category("load Vintage Soul on track 1 (Bass)") == "load sound (Bass)"
    assert step_category("load Dusty Fingers on track 3 (Drums)") == "load sound (Drums)"
    assert step_category("place loop Cop Show Clav 04 at bar 13") == "place loop"
    assert step_category("fader 4 (track 28) to -8 dB") == "faders"
    assert step_category("bounce") == "bounce"


def _report(tmp_path, genre, steps, ok=True):
    d = tmp_path / "test_x" / genre
    d.mkdir(parents=True)
    (d / "report.json").write_text(json.dumps({"ok": ok, "steps": steps}))


def test_summary_ranks_categories_and_lists_failures(tmp_path):
    _report(tmp_path, "boom-bap", [
        {"step": "load A on track 1 (Bass)", "ok": True, "seconds": 40.0},
        {"step": "place loop X at bar 13", "ok": False, "seconds": 48.0, "error": "LogicBusyError: busy"}],
        ok=False)
    _report(tmp_path, "trap", [
        {"step": "load B on track 1 (Bass)", "ok": True, "seconds": 20.0},
        {"step": "bounce", "ok": True, "seconds": 12.0}])
    text = summarize_song_reports(tmp_path)
    lines = text.splitlines()
    assert "2 song reports, 2.0 min in steps" in lines[0]
    rows = [ln.split()[0:3] for ln in lines if ln.startswith(("load", "place", "bounce"))]
    assert rows[0][:3] == ["load", "sound", "(Bass)"]          # 60 s: largest first
    assert rows[1][:2] == ["place", "loop"]
    assert "boom-bap" in text and "ok=False" in text
    assert "FAIL boom-bap place loop X at bar 13: LogicBusyError: busy" in text


def test_summary_is_empty_without_reports(tmp_path):
    assert summarize_song_reports(tmp_path) == ""
