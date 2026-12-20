"""Shared test guard: unit tests must never reach the real Logic Pro."""

from __future__ import annotations

import os
import re
import time

import pytest

from cli_anything.logic_pro.utils import macos_bridge as bridge


@pytest.fixture(autouse=True)
def no_real_osascript(request, monkeypatch):
    """Fail any unit test that would run osascript against the live app.

    Tests patch ``bridge.run_applescript`` (or ``subprocess.run``) themselves where they fake Logic; the
    real-Logic E2E module (test_full_e2e.py) is exempt.
    """
    if os.path.basename(str(request.fspath)) == "test_full_e2e.py":
        return

    real_run = bridge.subprocess.run

    def guarded(args, *a, **k):
        if args and os.path.basename(str(args[0])) == "osascript":
            raise AssertionError("unit test reached osascript (would drive the real Logic):\n"
                                 + str(k.get("input", ""))[:300])
        return real_run(args, *a, **k)
    monkeypatch.setattr(bridge.subprocess, "run", guarded)


@pytest.fixture(autouse=True)
def isolated_harness_home(request, monkeypatch, tmp_path):
    """Unit tests get a throwaway harness home and no catalogue override, so nothing they call
    (the catalogue, Drummer caches, the session) can read or write the user's real one (Codex C2,
    H3 review: `audio verify` reached the real catalogue). Tests that set their own home still
    win (their monkeypatch runs later); `gui` and `library` tests use the real home on purpose."""
    if request.node.get_closest_marker("gui") or request.node.get_closest_marker("library") \
            or os.path.basename(str(request.fspath)) == "test_full_e2e.py":
        return
    monkeypatch.setenv("CLI_ANYTHING_LOGIC_PRO_HOME", str(tmp_path / "harness-home"))
    monkeypatch.delenv("CLI_ANYTHING_LOGIC_PRO_CATALOG", raising=False)
    from cli_anything.logic_pro.core import catalog

    def no_real_library(*a, **k):
        raise AssertionError("unit test reached the real sound library (catalog.default_sources); "
                             "fake the lookup or mark the test `library`")
    monkeypatch.setattr(catalog, "default_sources", no_real_library)
    # Fake-Logic builds use made-up sounds: a probe "measures" its role's norm (no transpose).
    # test_octave.py tests the probe logic with its own measure.
    from cli_anything.logic_pro.core import octave, song

    def measure_as_norm(session, sound, role, timeout=120.0):
        octave.save(sound, song.ROLE_SHIFT[role], written=0, sounding=0.0)
        return {"sound": sound, "shift": song.ROLE_SHIFT[role]}
    monkeypatch.setattr(octave, "measure", measure_as_norm)


# ── test tiers: the smoke tier has a time budget ────────────────────────

SMOKE_BUDGET_SECONDS = 300.0


def smoke_budget_error(markexpr: str, seconds: float,
                       budget: float = SMOKE_BUDGET_SECONDS) -> str | None:
    """The failure message when a ``-m smoke`` run took longer than its budget, else None."""
    if "smoke" not in (markexpr or "").split() or "not smoke" in (markexpr or ""):
        return None
    if seconds <= budget:
        return None
    return (f"smoke tier took {seconds:.0f} s, over its {budget:.0f} s budget: move the slowest "
            "smoke test out of the tier (mark it slow) or make it faster")


def add_smoke_time(config, report) -> None:
    """Count a test phase's seconds toward the smoke budget only if the test is marked smoke (a
    `-m "mix or fx or smoke"` run must not charge the mix and fx tests to it)."""
    if "smoke" in report.keywords:
        config._smoke_seconds = getattr(config, "_smoke_seconds", 0.0) + report.duration


def pytest_runtest_logreport(report):
    import pytest as _pytest
    cfg = getattr(_pytest, "_logic_config", None)
    if cfg is not None:
        add_smoke_time(cfg, report)


def pytest_sessionstart(session):
    import pytest as _pytest
    _pytest._logic_config = session.config
    session.config._smoke_seconds = 0.0


def pytest_sessionfinish(session, exitstatus):
    seconds = getattr(session.config, "_smoke_seconds", None)
    if seconds is None:
        return
    error = smoke_budget_error(session.config.getoption("markexpr"), seconds)
    if error:
        print(f"\n[smoke budget] FAILED: {error}")
        if session.exitstatus == 0:
            session.exitstatus = 1


# ── C6 genres: the full suite builds 3 songs, not 10 ─────────────────────

def pytest_addoption(parser):
    parser.addoption("--all-genres", action="store_true",
                     help="build all 10 C6 genre songs (default: the 3 c6_quick genres)")


def run_all_genres(markexpr: str, flag: bool, env: str) -> bool:
    """All 10 genre builds run with --all-genres, LOGIC_ALL_GENRES=1, or a -m that names c6 itself;
    a plain run builds only the c6_quick three (they cover the known risks; measured 67 -> 47 min)."""
    if flag or env == "1":
        return True
    expr = markexpr or ""
    return bool(re.search(r"(?<!not )\bc6\b", expr))


def genre_skip_reason(keywords, run_all: bool) -> str | None:
    if run_all or "c6" not in keywords or "c6_quick" in keywords:
        return None
    return "full suite builds the 3 c6_quick genres; --all-genres (or -m c6) builds all 10"


def pytest_collection_modifyitems(config, items):
    run_all = run_all_genres(config.getoption("markexpr"), config.getoption("--all-genres"),
                             os.environ.get("LOGIC_ALL_GENRES", ""))
    for item in items:
        reason = genre_skip_reason(item.keywords, run_all)
        if reason:
            item.add_marker(pytest.mark.skip(reason=reason))


# ── C6 runs: where did the time go? ──────────────────────────────────────

def pytest_terminal_summary(terminalreporter, exitstatus, config):
    """After a ``-m c6`` / ``-m c6_quick`` run, sum the song build reports' step seconds."""
    if "c6" not in (config.getoption("markexpr") or ""):
        return
    from cli_anything.logic_pro.tests.timings import summarize_song_reports
    text = summarize_song_reports(config._tmp_path_factory.getbasetemp())
    if text:
        terminalreporter.write_sep("-", "C6 step times")
        terminalreporter.write_line(text)
