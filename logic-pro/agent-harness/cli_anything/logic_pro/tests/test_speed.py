"""D19 speed: the same readbacks, fewer seconds (Logic faked)."""

from __future__ import annotations

import pytest

from cli_anything.logic_pro.utils import macos_bridge as bridge

ROWS = ("VIEW\t914\t187\t325\t819\n"
        "Track 1 “Vintage Soul”\t914\t187\t325\t65\t974\n"
        "Track 2 “Worn Tape Piano”\t914\t252\t325\t65\t974\n")


class TestHeaderPath:
    """Finding "Tracks header" walks the window's AX tree (1.3 s of a 1.5 s read, measured
    2026-12-12); the element's path is kept and checked on each read (0.3 s)."""

    @pytest.fixture
    def fake(self, monkeypatch, tmp_path):
        monkeypatch.setenv("CLI_ANYTHING_LOGIC_PRO_HOME", str(tmp_path))
        monkeypatch.setattr(bridge, "_HEADER_PATH", None)
        calls = []
        replies = {}

        def run(script, *a, **k):
            kind = "find" if "pathTo" in script else "direct"
            calls.append((kind, script))
            r = replies.get(kind)
            if isinstance(r, Exception):
                raise r
            return r
        monkeypatch.setattr(bridge, "run_applescript", run)
        return calls, replies

    def test_first_read_finds_and_keeps_the_path(self, fake):
        calls, replies = fake
        replies["find"] = "PATH\t9,2,1,2,1,1\n" + ROWS
        heads = bridge.logic_track_headers()
        assert [h["name"] for h in heads] == ["Vintage Soul", "Worn Tape Piano"]
        assert heads[0]["name_x"] == 974 and heads[0]["frame"] == [914, 187, 325, 65]
        assert bridge._HEADER_PATH == [9, 2, 1, 2, 1, 1]

    def test_later_reads_go_straight_to_the_element(self, fake):
        calls, replies = fake
        replies["find"] = "PATH\t9,2\n" + ROWS
        replies["direct"] = ROWS
        bridge.logic_track_headers()
        heads = bridge.logic_track_headers()
        assert [c[0] for c in calls] == ["find", "direct"]
        assert "UI element 2 of (UI element 9 of (w))" in calls[1][1]
        assert 'is not "Tracks header"' in calls[1][1]          # the path is checked every time
        assert len(heads) == 2

    @pytest.mark.parametrize("stale", ["MOVED", bridge.AppleScriptError("Can’t get UI element 9")])
    def test_a_moved_element_falls_back_to_the_search(self, fake, stale):
        calls, replies = fake
        replies["find"] = "PATH\t9,2\n" + ROWS
        bridge.logic_track_headers()
        replies["direct"] = stale
        replies["find"] = "PATH\t10,2\n" + ROWS
        heads = bridge.logic_track_headers()
        assert [c[0] for c in calls] == ["find", "direct", "find"]
        assert bridge._HEADER_PATH == [10, 2] and len(heads) == 2


    def test_a_row_added_during_the_read_is_read_again(self, fake, monkeypatch):
        # full suite 2026-12-12 (boom-bap song): a track appeared between the bulk reads, so the
        # roles listed 3 rows and the descriptions 2 ("Can't make item 3 of {...}", -1700)
        calls, replies = fake
        replies["find"] = "PATH\t9,2\n" + ROWS
        bridge.logic_track_headers()
        answers = iter(["CHANGED", ROWS])
        replies["direct"] = None
        monkeypatch.setattr(bridge, "run_applescript",
                            lambda script, *a, **k: (calls.append(("direct", script)), next(answers))[1])
        monkeypatch.setattr(bridge.time, "sleep", lambda s: None)
        heads = bridge.logic_track_headers()
        assert len(heads) == 2 and [c[0] for c in calls] == ["find", "direct", "direct"]
        assert bridge._HEADER_PATH == [9, 2]                  # still kept: nothing moved
        assert "count of ds" in calls[-1][1]                  # the script compares the list sizes

    def test_rows_that_keep_changing_fail_clearly(self, fake, monkeypatch):
        calls, replies = fake
        replies["find"] = "PATH\t9,2\n" + ROWS
        bridge.logic_track_headers()
        replies["direct"] = "CHANGED"
        monkeypatch.setattr(bridge.time, "sleep", lambda s: None)
        with pytest.raises(RuntimeError, match="kept changing"):
            bridge.logic_track_headers()

    def test_the_path_is_kept_between_cli_calls(self, fake, monkeypatch, tmp_path):
        # each CLI call is a new process; the path is kept in the harness home and still checked
        monkeypatch.setenv("CLI_ANYTHING_LOGIC_PRO_HOME", str(tmp_path))
        calls, replies = fake
        replies["find"] = "PATH\t8,2,1\n" + ROWS
        replies["direct"] = ROWS
        bridge.logic_track_headers()
        monkeypatch.setattr(bridge, "_HEADER_PATH", None)          # a new process
        heads = bridge.logic_track_headers()
        assert [c[0] for c in calls] == ["find", "direct"] and len(heads) == 2
        assert "UI element 1 of (UI element 2 of (UI element 8 of (w)))" in calls[1][1]

    def test_a_broken_path_file_means_a_search(self, fake, monkeypatch, tmp_path):
        monkeypatch.setenv("CLI_ANYTHING_LOGIC_PRO_HOME", str(tmp_path))
        (tmp_path / "ax_paths.json").write_text("[oops")
        calls, replies = fake
        replies["find"] = "PATH\t9,2\n" + ROWS
        assert len(bridge.logic_track_headers()) == 2 and [c[0] for c in calls] == ["find"]

class TestStemSettle:
    """Logic renders every track's stem at once; with the expected count known, the files are
    done once that many stop growing (0.25 s polls), not after three 1 s polls."""

    @pytest.fixture
    def disk(self, monkeypatch, tmp_path):
        from cli_anything.logic_pro.core import audio
        sizes = iter([[10, 10, 10], [50, 50, 50], [90, 90, 90]] + [[90, 90, 90]] * 50)
        state = {"slept": 0.0, "now": [10, 10, 10]}
        names = ["Bass.wav", "Keys.wav", "Kit.wav"]

        def sleep(s):
            state["slept"] += s
            state["now"] = next(sizes)
        monkeypatch.setattr(audio.time, "sleep", sleep)
        monkeypatch.setattr(audio.os, "listdir", lambda d: list(names))
        monkeypatch.setattr(audio.os.path, "getsize",
                            lambda p: state["now"][names.index(audio.os.path.basename(p))])
        return audio, state

    def test_expected_count_settles_fast(self, disk):
        audio, state = disk
        files = audio._wait_stable_files("/x", 60, expected=3)
        assert len(files) == 3 and state["slept"] <= 3 * 1.0 + 0.75

    def test_without_a_count_the_old_settle_holds(self, disk):
        audio, state = disk
        audio._wait_stable_files("/x", 60)
        assert state["slept"] >= 5.0

    def test_fewer_files_than_expected_keeps_the_slow_settle(self, disk):
        audio, state = disk
        audio._wait_stable_files("/x", 60, expected=4)   # a 4th never comes: same as no count
        assert state["slept"] >= 5.0


class TestSlotSteps:
    """Cursor Up/Down between insert/send slots: Logic answers with the new digits and row 2 in
    one burst 0.02-0.28 s after the press (measured 2026-12-12); the harness waits for the digits
    and keeps at least 0.3 s from the press (row 2 can trail them)."""

    def test_each_step_keeps_a_minimum_for_row_2(self):
        # full suite 2026-12-12: an insert read right after the digits changed may still be the
        # last slot's (row 2 can trail the digits); each step keeps 0.3 s from the press
        from cli_anything.logic_pro.tests.test_mcu import _eq_fake
        fake, b = _eq_fake()
        b.ensure_mode("P", 1)
        t0 = b._time.monotonic()
        b.ensure_mode("P", 4)
        assert b._time.monotonic() - t0 >= 3 * 0.3, b._time.monotonic() - t0

    def test_a_late_answer_is_still_waited_for(self, monkeypatch):
        from cli_anything.logic_pro.tests.test_mcu import _eq_fake
        fake, b = _eq_fake()
        b.ensure_mode("P", 1)
        sent = []
        real_send = b.send
        b.send = lambda msgs: sent.append(msgs) or real_send(msgs)
        b.ensure_mode("P", 3)
        assert b.state.assignment() == "P3" and len(sent) == 2       # one press per slot, no extras


class TestPushWaits:
    """A V-Pot push or a Plug-in press is answered in 0.02-0.05 s (measured 2026-12-12); the
    harness waits for the LCD or the digits to change instead of a fixed 0.6-1.0 s."""

    def test_channel_view_without_fixed_waits(self):
        from cli_anything.logic_pro.tests.test_mcu import _eq_fake
        fake, b = _eq_fake()
        b.ensure_mode("P", 1)
        t = b._time.monotonic()
        assert b._channel_view()[0] == "Cha EQ" or b.state.assignment() == "PL"
        assert b._time.monotonic() - t < 0.8, b._time.monotonic() - t

    def test_open_plugin_without_fixed_waits(self):
        from cli_anything.logic_pro.tests.test_mcu import _eq_fake
        fake, b = _eq_fake()
        b.ensure_mode("P", 1)
        waits = []
        real = b._press_and_wait

        def timed(msgs, **k):
            t = b._time.monotonic()
            r = real(msgs, **k)
            waits.append(b._time.monotonic() - t)
            return r
        b._press_and_wait = timed
        info = b.open_plugin(0, 1, home=False)
        assert info["plugin"] == "ChaE" and fake.mode == "PE"
        # the push that opens the pages keeps 1.0 s (next test); the others were fixed 0.6-1.0 s
        assert len(waits) >= 3 and max(waits[:-1]) < 0.6 and waits[-1] >= 1.0, waits

    def test_the_first_page_press_waits_a_second_after_opening(self):
        # 2026-12-12: a Cursor press 0.4 s after the push that opens the pages got no "Page k/M"
        # (the plug-in read as 1 page); the old 1.0 s after that push is kept
        from cli_anything.logic_pro.core import mcu
        from cli_anything.logic_pro.tests.test_mcu import _eq_fake
        fake, b = _eq_fake()
        b.ensure_mode("P", 1)
        sent = []
        real = b.send
        b.send = lambda msgs: sent.append((b._time.monotonic(), msgs[0][1], b.state.assignment())) or real(msgs)
        b.open_plugin(0, 1)
        opened = [t for t, note, a in sent if note == mcu.VPOT_PUSH + 0 and a == "PL"][-1]
        first_page = next(t for t, note, a in sent if note in (mcu.CURSOR_LEFT, mcu.CURSOR_RIGHT) and t > opened)
        assert first_page - opened >= 1.0, first_page - opened

    def test_no_answer_still_stops(self):
        from cli_anything.logic_pro.tests.test_mcu import _eq_fake
        fake, b = _eq_fake()
        b.ensure_mode("P", 1)
        t = b._time.monotonic()
        b._press_and_wait([], limit=1.5)                    # nothing sent, nothing changes
        assert 1.5 <= b._time.monotonic() - t < 2.0


class TestLeave:
    def test_leaving_waits_for_the_names(self):
        # D19 tried closing without waiting ~2 s for the names after Pan; the next connection then
        # showed 0 strips ("Strip 1 does not exist") or digits "EQ" (2026-12-12). Kept: wait.
        from cli_anything.logic_pro.core import mix
        from cli_anything.logic_pro.tests.test_mcu import _eq_fake
        fake, b = _eq_fake()
        b.ensure_mode("P", 1)
        t = b._time.monotonic()
        mix._leave(b)
        assert fake.mode == "PN" and b._time.monotonic() - t >= 2.0, b._time.monotonic() - t
