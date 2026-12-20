"""C5 genre profiles: schema of the shipped YAML, and resolution against a fake catalogue."""

from __future__ import annotations

import json
import sqlite3

import pytest

from cli_anything.logic_pro.core import catalog, genres


@pytest.fixture
def fake_catalog(tmp_path, monkeypatch):
    db = tmp_path / "cat.db"
    con = sqlite3.connect(db)
    con.executescript(catalog._SCHEMA)
    rows = [
        ("kit:a/Trap Heat", "kit", "Trap Heat", "Instrument/Drums & Percussion/Electronic Drums", "trap", 1,
         {"engine": "Drum Machine Designer", "session_player_styles": ["Trap"]}),
        ("kit:a/808 Flex", "kit", "808 Flex", "Instrument/Drums & Percussion/Electronic Drums", "trap", 0, {}),
        ("patch:a/808 Bass", "patch", "808 Bass", "Instrument/Synthesizer/Bass", "trap", 1, {}),
        ("patch:a/Epic Cloud Formation", "patch", "Epic Cloud Formation", "Instrument/Synthesizer/Pad", "", 0, {}),
        ("patch:a/Golden Era Plate", "patch", "Golden Era Plate", "Aux/Reverb", "boom bap", 1, {}),
        ("pattern:a/808 Flex", "pattern", "808 Flex", "Patterns/Drums", "trap", 1, {}),
        ("session_player:Trap", "session_player", "Trap", "Session Players/Hip Hop", "trap", 1,
         {"player_type": "ElectronicDrummerV2", "default_patch": "Instrument/Drum Machine/Trap Heat.patch",
          "default_tempo": 70}),
    ]
    for i, (rid, typ, name, cat, g, ok, extra) in enumerate(rows):
        con.execute("insert into items (id, type, name, path, category, instrument, genres, complete, owner, extra)"
                    " values (?,?,?,?,?,?,?,?,?,?)", (rid, typ, name, f"/x/{name}", cat, "", g, ok, "factory",
                                                     json.dumps(extra)))
    for n, (tempo, pc, scale) in enumerate([(140, 0, "minor"), (150, 0, "minor"), (145, 5, "minor"), (70, 7, "minor")]):
        con.execute("insert into items (id, type, name, path, category, instrument, genres, key_pc, scale, tempo,"
                    " loop_kind, complete, owner, extra) values (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (f"loop:{n}", "loop", f"Trap Loop {n}", f"/x/l{n}.caf", "Drums/Kit", "Drums", "trap",
                     pc, scale, tempo, "audio", 1, "factory", "{}"))
    con.execute("insert into items_fts(items_fts) values('rebuild')")
    con.commit()
    con.close()
    def _open(db_path=None, src=None, auto_build=True):
        c = sqlite3.connect(db)
        c.row_factory = sqlite3.Row  # as catalog._open does
        return c
    monkeypatch.setattr(catalog, "_open", _open)
    return db


PROFILE = {
    "name": "trap", "title": "Trap", "tempo": {"min": 130, "max": 160, "default": 140},
    "session_players": ["Trap", "Nonexistent Style"], "loop_genre": "trap",
    "parts": {"drums": ["Trap Heat", "808 Flex", "Nope Kit"], "bass": ["808 Bass"],
              "pad": ["Epic Cloud Formation"], "fx": ["Golden Era Plate"]},
    "loops": [{"genre": "trap", "instrument": "Drums"}], "patterns": ["808 Flex", "Missing Pattern"],
    "progressions": "trap", "arrangement": [{"section": "hook", "bars": 8}], "mix": {"drums": 0},
}


class TestResolve:
    def test_only_real_complete_instrument_items_resolve(self, fake_catalog):
        r = genres.resolve(PROFILE)
        drums = r["parts"]["drums"]
        assert [d["name"] for d in drums["resolved"]] == ["Trap Heat"]
        reasons = {u["name"]: u["reason"] for u in drums["unavailable"]}
        assert "incomplete" in reasons["808 Flex"] and "not in the installed library" in reasons["Nope Kit"]
        assert drums["resolved"][0]["session_player_styles"] == ["Trap"]
        assert r["parts"]["bass"]["resolved"][0]["name"] == "808 Bass"
        assert r["parts"]["pad"]["resolved"] == []                    # hazard 13 patch refused
        assert "not an instrument patch" in r["parts"]["fx"]["unavailable"][0]["reason"]
        assert r["ok"] is True and r["missing_required"] == []

    def test_loops_patterns_players_stats_progressions(self, fake_catalog):
        r = genres.resolve(PROFILE)
        assert r["loops"][0]["total"] == 4 and r["loops"][0]["examples"]
        assert r["patterns"] == {"resolved": ["808 Flex"], "unavailable": ["Missing Pattern"]}
        sp = {p["style"]: p for p in r["session_players"]}
        assert sp["Trap"]["default_sound"] == "Trap Heat" and sp["Trap"]["default_tempo"] == 70
        assert sp["Nonexistent Style"]["available"] is False
        assert r["library"]["loops"] == 4 and r["library"]["tempo"]["median"] == 142.5
        assert r["library"]["top_keys"][0] == "C minor"
        assert r["progressions"] and all(p["genre"] == "trap" for p in r["progressions"])

    def test_missing_required_part_is_not_ok(self, fake_catalog):
        r = genres.resolve({**PROFILE, "parts": {"drums": ["Nope Kit"], "bass": ["808 Bass"]}})
        assert r["ok"] is False and r["missing_required"] == ["drums"]


class TestShippedProfiles:
    def test_starter_and_d18_genres_load(self):
        names = {p["name"] for p in genres.list_profiles()}
        assert names == {"boom-bap", "trap", "lo-fi", "house", "techno", "rnb", "pop", "rock",
                         "reggaeton", "cinematic", "uk-garage", "drill", "afrobeats",
                         "drum-and-bass", "jersey-club", "dancehall"}

    @pytest.mark.parametrize("alias,name", [("Boom Bap", "boom-bap"), ("boombap", "boom-bap"), ("R&B", "rnb"),
                                            ("neo soul", "rnb"), ("lofi", "lo-fi"), ("dembow", "reggaeton"),
                                            ("hip hop", "boom-bap"), ("electronic", "house"),
                                            ("UKG", "uk-garage"), ("dnb", "drum-and-bass")])
    def test_aliases(self, alias, name):
        assert genres.load_profile(alias)["name"] == name

    def test_every_profile_is_coherent(self):
        from cli_anything.logic_pro.core import theory
        for p in genres.all_profiles():
            t = p["tempo"]
            assert t["min"] <= t["default"] <= t["max"], p["name"]
            assert 50 <= p.get("swing", 50) <= 75, p["name"]
            assert "drums" in p["parts"] and "bass" in p["parts"], p["name"]
            assert theory.progressions(p["progressions"]), f"{p['name']}: no progressions"
            assert sum(s["bars"] for s in p["arrangement"]) >= 16
            assert set(p["mix"]) <= set(p["parts"]), f"{p['name']}: mix names a part it lacks"
            assert p["loops"], p["name"]

    def test_unknown_genre_and_bad_profile(self, tmp_path):
        with pytest.raises(LookupError, match="available"):
            genres.load_profile("polka")
        (tmp_path / "bad.yaml").write_text("name: bad\ntitle: Bad\ntempo: {min: 100, max: 90, default: 95}\n"
                                           "parts: {}\nloops: []\nprogressions: x\narrangement: []\nmix: {}\n")
        with pytest.raises(ValueError, match="tempo"):
            genres.all_profiles(tmp_path)

    def test_cli_list(self):
        from click.testing import CliRunner
        from cli_anything.logic_pro.logic_pro_cli import cli
        r = CliRunner().invoke(cli, ["--json", "genres", "list"])
        assert r.exit_code == 0 and len(json.loads(r.output)["genres"]) == 16
