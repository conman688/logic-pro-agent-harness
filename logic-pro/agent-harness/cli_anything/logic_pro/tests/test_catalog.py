"""Unit tests for core/catalog.py on a synthetic mini-library (no Logic, no real library)."""

from __future__ import annotations

import json
import os
import plistlib
import sqlite3
import urllib.parse
from unittest import mock

import pytest
from click.testing import CliRunner

from cli_anything.logic_pro import logic_pro_cli
from cli_anything.logic_pro.core import catalog as c


def _plist(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        plistlib.dump(data, f)


def _patch(root, rel, name=None, pads=None, tags=None, file_checks=None):
    path = os.path.join(root, rel)
    os.makedirs(path, exist_ok=True)
    channels = [{"Root": True, "Channel_name": name or os.path.basename(rel)[:-6],
                 "Channel_chaStrCategory": ""}]
    for note, pad_name, cat in pads or []:
        channels.append({"Channel_name": pad_name, "Channel_chaStrCategory": cat,
                         "Channel_metaPluginNoteNrInput": note})
    _plist(os.path.join(path, "data.plist"), {"channels": channels, "VersionPatches": 40014})
    if tags:
        _plist(os.path.join(path, "com.apple.musicapps.tags.plist"),
               {"MASKTagging": {k: [{"MASKTagLabel": v} for v in vs] for k, vs in tags.items()}})
    if file_checks is not None:
        _plist(os.path.join(path, "com.apple.musicapps.metadata.plist"), {"FileChecks": file_checks})
    return path


def _loops_db(path, loops):
    con = sqlite3.connect(path)
    con.executescript("""
      create table Loops (id integer, fileURL text, fileName text, key integer, numberOfBeats integer,
        timeSignatureTop integer, timeSignatureBottom integer, tempo integer, keyType integer,
        fileType integer, hasMidi integer, isWebLoop integer, lengthInSeconds real, hasChords integer);
      create table LoopsKeywords (loopId integer, instrumentType text, instrumentSubType text,
        genre text, descriptors text);
      create table JamPacks (identifier text, jamPackName text, manufacturer text, isVirtualJamPack integer);
      create table JamPackLoopRelation (jamPackId text, loopId integer);
      insert into JamPacks values ('pack1', '01 Hip Hop', 'Apple', 0);
    """)
    for lid, (fpath, key, key_type, tempo, beats, has_midi, ftype, web, inst, sub, genre, descs) in enumerate(loops, 1):
        url = "file://" + urllib.parse.quote(fpath)
        con.execute("insert into Loops values (?,?,?,?,?,4,4,?,?,?,?,?,4.0,0)",
                    (lid, url, os.path.basename(fpath), key, beats, tempo, key_type, ftype, has_midi, web))
        con.execute("insert into LoopsKeywords values (?,?,?,?,?)", (lid, inst, sub, genre, descs))
        con.execute("insert into JamPackLoopRelation values ('pack1', ?)", (lid,))
    con.commit()
    con.close()


@pytest.fixture
def lib(tmp_path):
    res = tmp_path / "Resources"
    patches = str(res / "Patches")
    samples = tmp_path / "samples"
    samples.mkdir()
    (samples / "kick.aif").write_bytes(b"FORM")
    _patch(patches, "Instrument/Drum Machine/Boom Bap.patch",
           pads=[(38, "Snare 1 - Boom Bap", "02 Snares"), (36, "Kick 1 - Boom Bap", "01 Kicks"),
                 (42, "Hi-Hat 1 - Boom Bap", "03 Hi-Hats")],
           file_checks=[str(samples / "kick.aif")])
    _patch(patches, "Instrument/Drum Machine/Lost Kit.patch", file_checks=[str(samples / "gone.aif")])
    _patch(patches, "Instrument/Drum Machine/Cached Broken.patch", file_checks=[])
    _patch(patches, "Instrument/Drum Machine/z01 Kit Pieces/01 Kicks/Kick 1 - Boom Bap.patch")
    _patch(patches, "Instrument/Drum Kit/SoCal.patch")
    _patch(patches, "Instrument/Drum Kit/z01 Multi-Channel Kits/Old School+.patch")
    _patch(patches, "Instrument/Synthesizer/Pad/Warm Pad.patch",
           tags={"Genres": ["Ambient"], "Aesthetic": ["LoFi", "Chill"], "Content Type": ["Patch"]})
    _patch(patches, "Instrument/Synthesizer/Bass/808 Bass.patch")
    os.makedirs(os.path.join(patches, "Instrument/Synthesizer/Bass/._Junk.patch"))
    cache = tmp_path / "PatchesFileChecksV1000"
    _plist(str(cache), {os.path.join(patches, "Instrument/Drum Machine/Cached Broken.patch"):
                        {"Complete": False, "MissingFiles": ["/x/missing.aif"]}})
    loops = tmp_path / "loops"
    loops.mkdir()
    for n in ("keys.caf", "drums.caf", "midi.caf", "shot.caf"):
        (loops / n).write_bytes(b"caff")
    db = str(tmp_path / "LogicLoopsDatabaseV10.db")
    _loops_db(db, [
        (str(loops / "keys.caf"), 55, 1, 91, 16, 0, 1, 0, "Keyboards", "Electric Piano", "Hip Hop", "Dark,Relaxed"),
        (str(loops / "drums.caf"), 0, 0, 122, 16, 0, 1, 0, "Drums", "Electronic Beats", "Deep House", "Grooving"),
        (str(loops / "midi.caf"), 48, 2, 120, 8, 1, 1, 0, "Keyboards", "Piano", "Modern RnB", "Cheerful"),
        (str(loops / "gone.caf"), 55, 1, 92, 16, 0, 1, 0, "Bass", "Electric Bass", "Hip Hop", ""),
        (str(loops / "shot.caf"), 55, 1, 90, 1, 0, 2, 0, "Drums", "Kick", "Hip Hop", ""),
        ("/old/Logic Pro X.app/web.caf", 55, 1, 90, 16, 0, 1, 1, "Keyboards", "Piano", "Hip Hop", ""),
    ])
    smap = str(res / "SessionPlayer.glibb" / "genreCharacterMap.plist")
    _plist(smap, {"Version": 1, "Genres": [{"Name": "Hip Hop", "Identifier": "x", "Characters": [
        {"Identifier": "Electronic Drummer - Boom Bap", "Name": "Boom Bap", "Type": "Type_ElectronicDrummerV2",
         "DefaultPatchLogic": "Instrument/Drum Machine/Boom Bap.patch", "DefaultTempo": 86},
        {"Identifier": "Electronic Drummer - Trap", "Name": "Trap", "Type": "Type_ElectronicDrummerV2",
         "DefaultPatchLogic": "Instrument/Drum Machine/Trap Heat.patch", "DefaultTempo": 70}]}]})
    pat = res / "Step Sequencer Settings" / "Patterns" / "Drums"
    pat.mkdir(parents=True)
    (pat / "Deep Dembow Beat.pattern").write_bytes(b"x")
    tmpl = res / "Project Templates" / "NewProject" / "01 Hip Hop.logicx"
    tmpl.mkdir(parents=True)
    pre = res / "Plug-In Settings" / "Alchemy" / "Pads"
    pre.mkdir(parents=True)
    (pre / "Big Pad.acp").write_bytes(b"x")
    (pre / "._Big Pad.acp").write_bytes(b"x")
    src = c.Sources(patch_roots=[(patches, "factory")], filechecks=str(cache), loops_db=db,
                    session_map=smap, pattern_roots=[str(res / "Step Sequencer Settings")],
                    template_roots=[str(res / "Project Templates")],
                    preset_roots=[(str(res / "Plug-In Settings"), "factory")],
                    library_link=str(samples))
    return src, str(tmp_path / "catalog.db")


def _names(res):
    return [r["name"] for r in res["results"]]


class TestBuild:
    def test_counts_and_exclusions(self, lib):
        src, db = lib
        meta = c.build(src, db)
        assert meta["counts"] == {"kit": 5, "kit_piece": 1, "patch": 2, "loop": 5, "session_player": 2,
                                  "pattern": 1, "template": 1, "preset": 1}
        assert meta["incomplete"] == {"kit": 2, "loop": 1}

    def test_kit_typing_and_pads(self, lib):
        src, db = lib
        c.build(src, db)
        bb = c.info("kit:Instrument/Drum Machine/Boom Bap", db_path=db, src=src)
        assert bb["extra"]["engine"] == "Drum Machine Designer"
        assert [p["note"] for p in bb["extra"]["pads"]] == [36, 38, 42]
        assert bb["extra"]["pads"][0] == {"note": 36, "name": "Kick 1 - Boom Bap", "category": "Kicks"}
        assert c.info("Old School+", db_path=db, src=src)["extra"]["engine"] == "Producer Kit"
        assert c.info("SoCal", db_path=db, src=src)["extra"]["engine"] == "Drum Kit Designer"
        assert c.info("Kick 1 - Boom Bap", db_path=db, src=src)["type"] == "kit_piece"

    def test_completeness_cache_then_filecheck(self, lib):
        src, db = lib
        c.build(src, db)
        assert c.info("Cached Broken", db_path=db, src=src)["complete"] is False      # from Logic's cache
        lost = c.info("Lost Kit", db_path=db, src=src)                              # from FileChecks stat
        assert lost["complete"] is False and lost["extra"]["missing_files"][0].endswith("gone.aif")
        assert c.info("Boom Bap", db_path=db, src=src)["matches"]  # ambiguous: kit + session player

    def test_session_player_genres_flow_to_kit(self, lib):
        src, db = lib
        c.build(src, db)
        kit = c.info("kit:Instrument/Drum Machine/Boom Bap", db_path=db, src=src)
        assert kit["extra"]["session_player_styles"] == ["Boom Bap"]
        assert {"boom bap", "hip hop"} <= set(kit["genres"])
        sp = c.info("session_player:Electronic Drummer - Boom Bap", db_path=db, src=src)
        assert sp["extra"]["default_tempo"] == 86

    def test_tags_give_genres(self, lib):
        src, db = lib
        c.build(src, db)
        pad = c.info("Warm Pad", db_path=db, src=src)
        assert {"ambient", "lofi"} <= set(pad["genres"]) and "LoFi" in pad["tags"]


class TestSearch:
    def test_text_and_type(self, lib):
        src, db = lib
        c.build(src, db)
        assert _names(c.search("808", types=["patch"], db_path=db, src=src)) == ["808 Bass"]
        res = c.search("boom", types=["kit"], db_path=db, src=src)
        assert _names(res) == ["Boom Bap"]

    def test_genre_alias_and_parent_fallback(self, lib):
        src, db = lib
        c.build(src, db)
        hh = c.search(types=["loop"], genre="hip-hop", db_path=db, src=src)
        assert _names(hh) == ["keys"]  # missing file, one-shot and web loop excluded
        trap = c.search(types=["loop"], genre="trap", db_path=db, src=src)
        assert _names(trap) == ["keys"]  # trap has no loop label: falls back to hip hop loops
        assert _names(c.search(types=["loop"], genre="house", db_path=db, src=src)) == ["drums"]
        with pytest.raises(ValueError, match="Unknown genre"):
            c.search(genre="polka", db_path=db, src=src)

    def test_key_bpm_kind_filters(self, lib):
        src, db = lib
        c.build(src, db)
        r = c.search(types=["loop"], key="Gm", bpm="85-95", db_path=db, src=src)
        assert _names(r) == ["keys"] and r["results"][0]["key"] == "G minor"
        assert _names(c.search(types=["loop"], key="G major", db_path=db, src=src)) == []
        assert _names(c.search(types=["loop"], loop_kind="midi", db_path=db, src=src)) == ["midi"]
        assert _names(c.search(types=["loop"], bpm="121-123", db_path=db, src=src)) == ["drums"]
        assert sorted(_names(c.search(types=["loop"], bpm="122", db_path=db, src=src))) == ["drums", "midi"]  # ±5
        allr = c.search(types=["loop"], include_incomplete=True, include_one_shots=True, db_path=db, src=src)
        assert sorted(_names(allr)) == ["drums", "gone", "keys", "midi", "shot"]

    def test_incomplete_hidden_by_default(self, lib):
        src, db = lib
        c.build(src, db)
        assert "Lost Kit" not in _names(c.search(types=["kit"], db_path=db, src=src))
        assert "Lost Kit" in _names(c.search(types=["kit"], include_incomplete=True, db_path=db, src=src))

    @pytest.mark.parametrize("text,expected", [("Gm", (7, "minor")), ("G minor", (7, "minor")),
                                               ("Bb", (10, None)), ("F# major", (6, "major")),
                                               ("Db min", (1, "minor")), ("c", (0, None))])
    def test_parse_key(self, text, expected):
        assert c.parse_key(text) == expected

    def test_bad_inputs(self, lib):
        src, db = lib
        c.build(src, db)
        with pytest.raises(ValueError):
            c.parse_key("H minor")
        with pytest.raises(ValueError):
            c.parse_bpm("95-80")
        with pytest.raises(ValueError):
            c.search(types=["drumkit"], db_path=db, src=src)

    def test_auto_rebuild_when_sources_change(self, lib):
        src, db = lib
        c.build(src, db)
        before = c.stats(db, src)["built_at"]
        st = os.stat(src.loops_db)
        os.utime(src.loops_db, (st.st_atime, st.st_mtime + 100))
        with mock.patch.object(c, "build", wraps=c.build) as rebuilt:
            c.search("keys", db_path=db, src=src)
        rebuilt.assert_called_once()
        assert c.stats(db, src)["built_at"] >= before

    def test_info_missing(self, lib):
        src, db = lib
        c.build(src, db)
        with pytest.raises(LookupError):
            c.info("No Such Sound", db_path=db, src=src)

    def test_stats_by_genre(self, lib):
        src, db = lib
        c.build(src, db)
        s = c.stats(db, src)
        assert s["by_genre"]["hip hop"]["loop"] >= 1 and s["by_genre"]["hip hop"]["kit"] == 1


class TestLibraryStatus:
    def test_unmounted_volume(self, tmp_path):
        src = c.Sources([], None, None, None, [], [], [], library_link=str(tmp_path / "nope"))
        st = c.library_status(src)
        assert st["library_ok"] is False and st["loops_db_ok"] is False


class TestCLI:
    def test_sounds_search_json(self, lib, tmp_path, monkeypatch):
        src, _db = lib
        monkeypatch.setenv("CLI_ANYTHING_LOGIC_PRO_HOME", str(tmp_path / "home"))
        with mock.patch.object(c, "default_sources", return_value=src):
            runner = CliRunner()
            res = runner.invoke(logic_pro_cli.cli, ["--json", "sounds", "search", "--type", "loop",
                                                    "--genre", "hip hop", "--key", "G minor"], obj={})
            data = json.loads(res.output)
            assert res.exit_code == 0 and data["total"] == 1 and data["results"][0]["key"] == "G minor"
            res = runner.invoke(logic_pro_cli.cli, ["--json", "sounds", "search", "--genre", "polka"], obj={})
            assert res.exit_code == 1 and json.loads(res.output)["error_type"] == "ValueError"
            res = runner.invoke(logic_pro_cli.cli, ["sounds", "search", "boom", "--type", "kit"], obj={})
            assert res.exit_code == 0 and "Boom Bap" in res.output


def test_catalog_path_env_override(tmp_path, monkeypatch):
    from cli_anything.logic_pro.core import catalog
    monkeypatch.setenv("CLI_ANYTHING_LOGIC_PRO_CATALOG", str(tmp_path / "shared.db"))
    assert catalog.default_catalog_path() == tmp_path / "shared.db"
    monkeypatch.delenv("CLI_ANYTHING_LOGIC_PRO_CATALOG")
    monkeypatch.setenv("CLI_ANYTHING_LOGIC_PRO_HOME", str(tmp_path / "home"))
    assert catalog.default_catalog_path() == tmp_path / "home" / "catalog.db"


def test_classify_patch_both_layouts():
    from cli_anything.logic_pro.core.catalog import classify_patch as c
    # Logic 11 (app Resources/Patches)
    assert c(["Instrument", "Drum Machine"]) == ("kit", "Drum Machine Designer")
    assert c(["Instrument", "Drum Machine", "Kit Pieces", "Kicks"]) == ("kit_piece", None)
    assert c(["Instrument", "Drum Kit"]) == ("kit", "Drum Kit Designer")
    assert c(["Instrument", "Drum Kit", "Multi-Channel Kits"]) == ("kit", "Producer Kit")
    # Logic 12 (Logic Pro Library.bundle/Patches)
    dp = ["Instrument", "Drums & Percussion"]
    assert c(dp + ["Electronic Drums"]) == ("kit", "Drum Machine Designer")
    assert c(dp + ["Electronic Drums", "Kit Pieces", "Kicks"]) == ("kit_piece", None)
    assert c(dp + ["Acoustic Drums"]) == ("kit", "Drum Kit Designer")
    assert c(dp + ["Acoustic Drums", "Multi-Channel Kits"]) == ("kit", "Producer Kit")
    assert c(dp + ["Percussion"]) == ("patch", None)
    assert c(["Instrument", "Synthesizer", "Pad"]) == ("patch", None)
    assert c(["Audio", "Drum Machine"]) == ("patch", None)


def test_bundle_sample_matching(tmp_path):
    """Logic 12 resolves 11.x FileChecks paths to <bundle>/Samples/…/<folder>/<stem>.caf."""
    from cli_anything.logic_pro.core import catalog
    d = tmp_path / "Samples" / "Alchemy Samples" / "Synth" / "Analog" / "Big Multi Layer"
    d.mkdir(parents=True)
    (d / "Big Multi Layer C7.caf").write_bytes(b"")
    exs = tmp_path / "Plug-In Settings" / "Sampler" / "z_Internal" / "Drum Kit Designer HiHat"
    exs.mkdir(parents=True)
    (exs / "Stadium Kit HiHat.exs").write_bytes(b"")
    idx = catalog.bundle_sample_index(str(tmp_path))
    assert catalog.sample_present("/Library/Application Support/Logic/Sampler Instruments/03 Drums & "
                                  "Percussion/04 Drum Kit Designer/Drum Kit Designer HiHat/"
                                  "Stadium Kit HiHat.exs", idx)
    old = "/Library/Application Support/Logic/Alchemy Samples/Synth/Analog/Big Multi Layer/"
    assert catalog.sample_present(old + "Big Multi Layer C7.wav", idx)
    assert not catalog.sample_present(old + "Big Multi Layer C3.wav", idx)
    # a renamed folder still finds the same file by its stem
    assert catalog.sample_present("/Library/Application Support/Logic/Alchemy Samples/Old Name/"
                                  "Big Multi Layer C7.wav", idx)
    assert catalog.sample_present(str(d / "Big Multi Layer C7.caf"), None)  # 11.x: plain exists


def test_find_library_bundle_from_v11_loop_index(tmp_path):
    import sqlite3
    from cli_anything.logic_pro.core import catalog
    bundle = tmp_path / "Ext" / "Logic Pro Library.bundle"
    (bundle / "Apple Loops").mkdir(parents=True)
    db = tmp_path / "LogicLoopsDatabaseV11.db"
    con = sqlite3.connect(db)
    con.execute("create table Loops (id integer primary key, fileURL text)")
    url = "file://" + str(bundle / "Apple Loops" / "A Loop.caf").replace(" ", "%20")
    con.execute("insert into Loops (fileURL) values (?)", (url,))
    con.commit(); con.close()
    assert catalog.find_library_bundle(str(db)) == str(bundle)
    (tmp_path / "Ext" / "Logic").mkdir()   # the 11.x folder; the bundle sits next to it
    assert catalog.find_library_bundle(str(tmp_path / "missing.db"),
                                       str(tmp_path / "Ext" / "Logic")) == str(bundle)


def test_kit_pads_reads_a_kits_pad_map_and_never_builds(tmp_path):
    import json
    import sqlite3
    db = tmp_path / "c.db"
    assert c.kit_pads("Platinum Cuts", db_path=db) is None and not db.exists()
    con = sqlite3.connect(db)
    con.execute("create table items (type text, name text, extra text)")
    con.execute("insert into items values ('kit', 'Platinum Cuts', ?)", (json.dumps({"pads": [
        {"note": 36, "name": "Kick 1 - Platinum Cuts"}, {"note": 53, "name": "Kick 2 - Platinum Cuts"}]}),))
    con.execute("insert into items values ('patch', 'Deep 808 Bass', '{}')")
    con.commit()
    con.close()
    assert c.kit_pads("Platinum Cuts", db_path=db) == {36: "Kick 1 - Platinum Cuts",
                                                            53: "Kick 2 - Platinum Cuts"}
    assert c.kit_pads("Deep 808 Bass", db_path=db) is None
    assert c.kit_pads("No Such Kit", db_path=db) is None
