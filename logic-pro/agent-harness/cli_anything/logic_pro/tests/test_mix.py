"""1.3: `mix set/status` by Logic track number, against the fake Logic of test_mcu (no MIDI, no Logic)."""

from __future__ import annotations

import json
from unittest import mock

import pytest
from click.testing import CliRunner

from cli_anything.logic_pro import logic_pro_cli
from cli_anything.logic_pro.core import mcu
from cli_anything.logic_pro.core import mix
from cli_anything.logic_pro.tests.test_mcu import FakeLogic, _real_bridge

# a closed Drum Machine Designer kit on track 3: Logic numbers the next track 28 (its 4th strip)
HEADERS = [{"index": 1, "name": "Bass"}, {"index": 2, "name": "Keys"},
           {"index": 3, "name": "Dusty Fingers"}, {"index": 28, "name": "Audio 1"}]
STRIPS = ["Bass", "Keys", "DstFng", "Audio1", "St Out", "Master"]


@pytest.fixture
def logic(monkeypatch, tmp_path):
    # `fx` keeps plug-in page maps in the harness home (D19): never the user's real one here
    monkeypatch.setenv("CLI_ANYTHING_LOGIC_PRO_HOME", str(tmp_path / "home"))
    fake = FakeLogic(STRIPS, offset=0)
    with mock.patch.object(mcu, "McuBridge", side_effect=lambda *a, **k: _real_bridge(fake)), \
            mock.patch.object(mix.bridge, "logic_track_headers", return_value=HEADERS), \
            mock.patch.object(mcu, "_wait_after_last_close", lambda: None):
        yield fake


class TestMapping:
    def test_track_numbers_map_to_visible_order(self):
        strips = mix.track_strips(HEADERS)
        assert strips[28] == {"strip": 4, "name": "Audio 1"} and strips[3]["strip"] == 3

    def test_unknown_track_lists_the_numbers(self):
        with pytest.raises(LookupError, match=r"\[1, 2, 3, 28\]"):
            mix.strip_for_track(4, mix.track_strips(HEADERS))


class TestMixSet:
    def test_volume_pan_mute_solo_on_track_28(self, logic):
        r = mix.mix_set(28, volume=-6, pan=-20, mute=True, solo=True, timeout=5)
        assert r["verified"] and r["strip"] == 4 and r["track_name"] == "Audio 1" and r["lcd_name"] == "Audio1"
        assert r["set"]["volume"]["value"] == pytest.approx(-6.0, abs=0.05)
        assert r["set"]["pan"] == {"value": -20, "was": 0, "verified": True}
        assert r["set"]["mute"]["value"] is True and r["set"]["solo"]["value"] is True
        assert logic.pan[3] == -20 and logic.mute[3] and logic.solo[3]
        assert not logic.mute[2] and logic.pan[2] == 0          # the kit strip is untouched

    def test_only_what_is_given_changes(self, logic):
        logic.mute[0] = True
        r = mix.mix_set(1, mute=False, timeout=5)
        assert list(r["set"]) == ["mute"] and r["set"]["mute"] == {"value": False, "was": True, "verified": True}
        assert logic.faders[0] == mcu.ZERO_DB and logic.pan[0] == 0

    def test_nothing_to_set_and_pan_range(self, logic):
        with pytest.raises(ValueError, match="Nothing to set"):
            mix.mix_set(1, timeout=5)
        with pytest.raises(ValueError, match="pan"):
            mix.mix_set(1, pan=70, timeout=5)

    def test_status_joins_tracks_and_strips(self, logic):
        logic.pan[1], logic.mute[3] = 12, True
        st = mix.mix_status(timeout=5, levels=False)
        assert [(t["track"], t["strip"], t["name"]) for t in st["tracks"]] == [
            (1, 1, "Bass"), (2, 2, "Keys"), (3, 3, "Dusty Fingers"), (28, 4, "Audio 1")]
        assert st["tracks"][1]["pan"] == 12 and st["tracks"][3]["mute"] is True
        assert [s["lcd_name"] for s in st["other_strips"]] == ["St Out", "Master"]


class TestCli:
    def test_mix_set_json_and_exit_code(self, logic):
        res = CliRunner().invoke(logic_pro_cli.cli, ["--json", "mix", "set", "28", "--volume", "-6",
                                                     "--pan", "-20", "--mute"])
        assert res.exit_code == 0, res.output
        out = json.loads(res.output)
        assert out["ok"] is True and out["set"]["pan"]["value"] == -20

    def test_unverified_exits_4(self, logic):
        with mock.patch.object(mix, "mix_set", return_value={"verified": False, "set": {}}):
            res = CliRunner().invoke(logic_pro_cli.cli, ["--json", "mix", "set", "1", "--solo"])
        assert res.exit_code == 4 and json.loads(res.output)["ok"] is False

    def test_pan_range_is_checked_by_the_cli(self):
        res = CliRunner().invoke(logic_pro_cli.cli, ["mix", "set", "1", "--pan", "64"])
        assert res.exit_code == 2


class TestSends:
    """1.4: `mix send TRACK --bus N --level DB` and `mix insert`, read back over the surface."""

    def test_send_creates_the_aux_and_sets_the_level(self, logic):
        r = mix.mix_send(2, bus=1, level=-10, timeout=5)
        assert r["verified"] and r["strip"] == 2 and r["slot"] == 1
        assert r["set"]["bus"]["value"] == "Bus 1" and r["set"]["level"]["value"] == pytest.approx(-10, abs=0.5)
        assert r["created_strips"] == ["Aux 1"]
        assert logic.names[4] == "Aux 1" and logic.sends[(1, 1)][0] == 3
        assert logic.mode == "PN"                  # left in pan mode for the next reader
        again = mix.mix_send(28, bus=1, level=-3, timeout=5)
        assert again["created_strips"] == [] and again["verified"]

    def test_level_needs_a_send(self, logic):
        with pytest.raises(RuntimeError, match="no send"):
            mix.mix_send(1, level=-6, timeout=5)

    def test_nothing_to_set_and_ranges(self, logic):
        with pytest.raises(ValueError, match="Nothing to set"):
            mix.mix_send(1, timeout=5)
        with pytest.raises(ValueError, match="level"):
            mix.mix_send(1, bus=1, level=7, timeout=5)
        with pytest.raises(ValueError, match="slot"):
            mix.mix_send(1, bus=1, slot=9, timeout=5)

    def test_insert_on_an_aux_by_name_and_on_a_track(self, logic):
        mix.mix_send(2, bus=1, level=-10, timeout=5)
        r = mix.mix_insert("Aux 1", "ChromaVerb", timeout=5)
        assert r["verified"] and r["strip"] == 5 and logic.inserts[(4, 1)] == "ChromaVerb"
        r2 = mix.mix_insert("28", "Compressor", timeout=5)
        assert r2["verified"] and r2["track"] == 28 and logic.inserts[(3, 1)] == "Compressor"
        with pytest.raises(LookupError, match="No strip"):
            mix.mix_insert("Aux 9", "ChromaVerb", timeout=5)

    def test_status_lists_sends_and_inserts(self, logic):
        mix.mix_send(2, bus=1, level=-10, timeout=5)
        mix.mix_insert("Aux 1", "ChromaVerb", timeout=5)
        st = mix.mix_status(timeout=5, levels=False)
        keys = st["tracks"][1]
        assert keys["sends"][0]["dest"] == "Bus 1" and keys["sends"][0]["level"] == pytest.approx(-10, abs=0.5)
        aux = next(s for s in st["other_strips"] if s["lcd_name"] == "Aux 1")
        assert aux["inserts"] == [{"slot": 1, "plugin": "ChrVer"}] and aux["sends"] == []

    def test_cli_send_and_insert(self, logic):
        res = CliRunner().invoke(logic_pro_cli.cli, ["--json", "mix", "send", "2", "--bus", "1", "--level", "-10"])
        assert res.exit_code == 0, res.output
        assert json.loads(res.output)["created_strips"] == ["Aux 1"]
        res = CliRunner().invoke(logic_pro_cli.cli, ["--json", "mix", "insert", "Aux 1", "ChromaVerb"])
        assert res.exit_code == 0, res.output
        res = CliRunner().invoke(logic_pro_cli.cli, ["mix", "send", "2", "--level", "9"])
        assert res.exit_code == 2
        res = CliRunner().invoke(logic_pro_cli.cli, ["mix", "send", "2", "--level", "-inf", "--bus", "1"])
        assert res.exit_code == 0, res.output

    def test_strips_that_are_not_tracks_are_marked(self, logic):
        # Bus Ride (2026-12-10): a patch's own reverb Aux is named after its plug-in ("LR/Lar"),
        # not "Aux N", and a send to its bus creates nothing: the agent needs the Aux list
        logic._insert_strip(4, "LR/Lar")
        logic.aux_buses[1] = "LR/Lar"
        logic.sends[(0, 1)] = [3, 40]               # the bass patch's own send feeds it
        st = mix.mix_status(timeout=5, levels=False, sends=False, inserts=False)
        assert [(s["lcd_name"], s["kind"]) for s in st["other_strips"]] == [
            ("LR/Lar", "aux"), ("St Out", "output"), ("Master", "master")]
        r = mix.mix_send(2, bus=1, level=-8, timeout=5)
        assert r["created_strips"] == [] and r["aux_strips"] == ["LR/Lar"]

    def test_send_to_a_bus_a_kit_uses_is_undone(self, logic):
        # Bus Ride (2026-12-10): a Drum Machine Designer kit keeps Auxes that are not mixer strips
        # on buses of its own; a send there creates no strip and feeds the kit's sub-mix
        logic.hidden_buses = {2}
        with pytest.raises(RuntimeError, match="Bus 2 already feeds"):
            mix.mix_send(2, bus=2, level=-10, timeout=5)
        assert (1, 1) not in logic.sends and logic.mode == "PN"
        logic.sends[(1, 1)] = [4, 60]               # Bus 2 again, but it was there before: kept
        logic.hidden_buses = {3}
        with pytest.raises(RuntimeError, match="Bus 3"):
            mix.mix_send(2, bus=3, timeout=5)
        assert logic.sends[(1, 1)] == [4, 60]       # put back where it was

    def test_remove_a_send(self, logic):
        logic.sends[(1, 2)] = [3, 60]
        r = mix.mix_send(2, slot=2, remove=True, timeout=5)
        assert r["verified"] and r["set"]["bus"] == {"value": None, "was": "Bus 1", "verified": True}
        assert (1, 2) not in logic.sends
        with pytest.raises(ValueError, match="remove"):
            mix.mix_send(2, bus=1, remove=True, timeout=5)
        res = CliRunner().invoke(logic_pro_cli.cli, ["--json", "mix", "send", "2", "--slot", "2", "--remove"])
        assert res.exit_code == 0, res.output


class TestFx:
    """1.5: `fx add / params / set` on a track or strip, over the surface's plug-in pages."""

    def test_add_then_set_a_parameter_on_a_track(self, logic):
        r = mix.mix_insert(2, "Channel EQ", timeout=5)
        assert r["verified"] and logic.inserts[(1, 1)] == "Channel EQ"
        s = mix.fx_set(2, "Pea1Ga", "-6", timeout=5)
        assert s["verified"] and s["track"] == 2 and s["strip"] == 2 and s["number"] == -6.0
        assert logic.param_value(1, 1, "Pea1Ga") == "-6.0 dB" and logic.mode == "PN"

    def test_page_map_is_kept_between_calls(self, logic, monkeypatch, tmp_path):
        # D19 (5): each `fx set` is its own CLI call; the plug-in's page map is kept in the
        # harness home so the next call skips homing and walking
        monkeypatch.setenv("CLI_ANYTHING_LOGIC_PRO_HOME", str(tmp_path))
        logic.inserts[(1, 1)] = "Channel EQ"
        assert mix.fx_set(2, "MasGai", "+3", timeout=5)["verified"]
        saved = json.loads((tmp_path / "fx_pages.json").read_text())
        assert saved["ChaE"]["pages"] == 6 and "6" in saved["ChaE"]["cells"]
        presses = []
        real = mcu.McuBridge._page_press
        monkeypatch.setattr(mcu.McuBridge, "_page_press",
                            lambda self, right, *a: presses.append(right) or real(self, right, *a))
        s = mix.fx_set(2, "MasGai", "+1", timeout=5)          # page 6 again
        assert s["verified"] and len(presses) <= 2, presses

    def test_a_broken_page_map_file_is_ignored(self, logic, monkeypatch, tmp_path):
        monkeypatch.setenv("CLI_ANYTHING_LOGIC_PRO_HOME", str(tmp_path))
        (tmp_path / "fx_pages.json").write_text("{not json")
        logic.inserts[(1, 1)] = "Channel EQ"
        assert mix.fx_set(2, "Pea1Ga", "-6", timeout=5)["verified"]
        assert "ChaE" in json.loads((tmp_path / "fx_pages.json").read_text())

    def test_params_on_an_aux_by_name(self, logic):
        mix.mix_send(2, bus=1, level=-10, timeout=5)
        mix.mix_insert("Aux 1", "ChromaVerb", slot=2, timeout=5)
        r = mix.fx_params("Aux 1", slot=2, timeout=5)
        assert r["strip"] == 5 and r["pages"] == 2 and [q["index"] for q in r["params"]] == list(range(1, 11))
        with pytest.raises(LookupError, match="empty"):
            mix.fx_params("Aux 1", slot=1, timeout=5)

    def test_cli(self, logic):
        logic.inserts[(0, 1)] = "Channel EQ"
        run = lambda *a: CliRunner().invoke(logic_pro_cli.cli, ["--json", "fx", *a])
        res = run("set", "1", "Pea1Ga", "-6")
        assert res.exit_code == 0, res.output
        assert json.loads(res.output)["value"] == "-6.0dB" or json.loads(res.output)["number"] == -6.0
        res = run("set", "1", "HiShGa", "40")
        assert res.exit_code == 4 and json.loads(res.output)["ok"] is False
        res = run("params", "1")
        assert res.exit_code == 0 and len(json.loads(res.output)["params"]) == 40
        res = run("add", "1", "Compressor", "--slot", "2")
        assert res.exit_code == 0, res.output
        assert run("set", "1", "Nonesuch", "1").exit_code != 0
        res = run("set", "1", "Pea1Ga", "-4", "HiShGa", "-9")         # D19: several in one call
        assert res.exit_code == 0, res.output
        out = json.loads(res.output)
        assert out["ok"] and [x["param"] for x in out["set"]] == ["Pea1Ga", "HiShGa"]
        assert logic.param_value(0, 1, "HiShGa") == "-9.0 dB"
        assert run("set", "1", "Pea1Ga", "-4", "HiShGa").exit_code == 2   # a name without a value


def test_output_strip_is_found_by_name():
    from cli_anything.logic_pro.core import mix

    class B:
        def __init__(self, names):
            self.names = names

        def scan(self, levels=True):
            return [{"name": n} for n in self.names]
    assert mix.output_strip(B(["Slow Jam", "Bass", "Aux 1", "St Out", "Master"])) == 4
    with pytest.raises(LookupError, match="St Out"):
        mix.output_strip(B(["Slow Jam", "Master"]))
