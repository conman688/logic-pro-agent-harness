"""Unit tests for the test-time cuts: the full suite runs 3 C6 genres, and pick.py picks tests
from the diff."""

from __future__ import annotations

import pytest

from cli_anything.logic_pro.tests import conftest
from cli_anything.logic_pro.tests.pick import plan

CORE = "logic-pro/agent-harness/cli_anything/logic_pro/core/"


class TestAllGenres:
    @pytest.mark.parametrize("markexpr,flag,env,expected", [
        ("", False, "", False),               # plain full suite: 3 genres
        ("c6_quick", False, "", False),
        ("not c6", False, "", False),
        ("c6", False, "", True),              # asking for c6 by name: all 10
        ("c6 or d0", False, "", True),
        ("", True, "", True),                 # --all-genres
        ("", False, "1", True),               # LOGIC_ALL_GENRES=1
    ])
    def test_run_all_genres(self, markexpr, flag, env, expected):
        assert conftest.run_all_genres(markexpr, flag, env) is expected

    def test_only_non_quick_c6_items_are_skipped(self):
        assert conftest.genre_skip_reason({"c6", "gui"}, run_all=False)
        assert conftest.genre_skip_reason({"c6", "c6_quick"}, run_all=False) is None
        assert conftest.genre_skip_reason({"c6"}, run_all=True) is None
        assert conftest.genre_skip_reason({"mix", "gui"}, run_all=False) is None


class TestSelect:
    def test_docs_only_runs_unit_tests_only(self):
        p = plan(["logic-pro/agent-harness/ROADMAP.md", "README.md"])
        assert p["logic"] is None and not p["full"]

    def test_mcu_change_runs_the_surface_markers(self):
        p = plan([CORE + "mcu.py"])
        for m in ("d0", "mix", "sends", "fx", "smoke"):
            assert m in p["logic"]
        assert "c6" not in p["logic"]

    def test_song_change_runs_quick_genres_and_drums(self):
        p = plan([CORE + "song.py"])
        assert "c6_quick" in p["logic"] and "d18" in p["logic"]

    def test_genre_yaml_runs_c5_and_quick_genres(self):
        p = plan(["logic-pro/agent-harness/cli_anything/logic_pro/genres/trap.yaml"])
        assert "c5" in p["logic"] and "c6_quick" in p["logic"]

    @pytest.mark.parametrize("path", [CORE + "session.py", CORE + "brand_new.py",
                                      "logic-pro/agent-harness/cli_anything/logic_pro/logic_pro_cli.py",
                                      "logic-pro/agent-harness/cli_anything/logic_pro/tests/test_full_e2e.py"])
    def test_shared_or_unknown_code_runs_the_full_suite(self, path):
        assert plan([path])["full"]

    def test_unit_test_change_runs_unit_tests_only(self):
        p = plan(["logic-pro/agent-harness/cli_anything/logic_pro/tests/test_drums.py"])
        assert p["logic"] is None and not p["full"]

    def test_reasons_name_each_file(self):
        p = plan([CORE + "mcu.py", "README.md"])
        assert any("mcu.py" in r for r in p["reasons"]) and any("README.md" in r for r in p["reasons"])
