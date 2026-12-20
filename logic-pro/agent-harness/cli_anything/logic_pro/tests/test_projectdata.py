"""D4: offline ProjectData decoder, explain and diff (no Logic).

Two kinds of input:
* real saves made by Logic 12.4 (``fixtures/d4``): A = 2 tracks of Studio Grand, one MIDI region
  each at bar 1; B = A + a 4-beat region ("Track 1", G4 A4) placed on track 2 at bar 3;
  D = A + the same region at bar 5; E = A with "808 Bass" loaded on track 2;
* synthetic ProjectData built below, for layouts the real saves do not show.
"""

from __future__ import annotations

import gzip
import shutil
import struct
from pathlib import Path

import pytest

from cli_anything.logic_pro.core import projectdata as pd

FIX = Path(__file__).parent / "fixtures" / "d4"


def bundle_from_fixture(tmp_path: Path, name: str) -> Path:
    alt = tmp_path / f"{name}.logicx" / "Alternatives" / "000"
    alt.mkdir(parents=True)
    (alt / "ProjectData").write_bytes(gzip.decompress((FIX / f"{name}.ProjectData.gz").read_bytes()))
    shutil.copy(FIX / f"{name}.MetaData.plist", alt / "MetaData.plist")
    return alt.parent.parent


@pytest.fixture
def saves(tmp_path):
    return {n: pd.explain(bundle_from_fixture(tmp_path, n)) for n in "ABDE"}


# ── real Logic 12.4 saves ──────────────────────────────────────────────


class TestRealSaves:
    def test_every_fixture_parses_end_to_end(self):
        for n in "ABDE":
            blob = gzip.decompress((FIX / f"{n}.ProjectData.gz").read_bytes())
            chunks = pd.read_chunks(blob)
            assert chunks[0].tag == "Song"
            assert chunks[-1].offset + pd.CHUNK_HEADER + len(chunks[-1].data) == len(blob)

    def test_base_tracks_sounds_and_regions(self, saves):
        a = saves["A"]
        assert (a["tempo_bpm"], a["time_signature"], a["key"]) == (100.0, "4/4", "C major")
        assert [t["name"] for t in a["tracks"]] == ["Studio Grand", "Studio Grand"]
        t1 = a["tracks"][0]
        assert t1["kind"] == "instrument" and t1["channel"] == 5
        assert t1["instrument"]["name"] == "Piano"
        assert (t1["patch"], t1["category"]) == ("Studio Grand", "Acoustic Piano")
        assert [p["name"] for p in t1["inserts"]] == ["Channel EQ", "Compressor", "ChromaVerb"]
        assert t1["inserts"][2]["preset"] == "Studio One"
        regs = [(t["index"], r["name"], r["start"], r["start_beats"], r["length_beats"],
                 r["notes"], r.get("pitch_range")) for t in a["tracks"] for r in t["regions"]]
        assert regs == [(1, "Track 1", "1 1", 0.0, 16.0, 1, [60, 60]),
                        (2, "Track 2", "1 1", 0.0, 8.0, 1, [36, 36])]

    def test_hidden_output_track_is_not_listed(self, saves):
        assert all(t["name"] != "Stereo Out" for e in saves.values() for t in e["tracks"])

    def test_placed_region_position_length_and_notes(self, tmp_path):
        b = pd.explain(bundle_from_fixture(tmp_path, "B"), with_notes=True)
        placed = [r for r in b["tracks"][1]["regions"] if r["start_beats"] == 8.0]
        assert len(placed) == 1
        r = placed[0]
        assert (r["name"], r["start"], r["length_beats"], r["end_beats"]) == ("Track 1", "3 1", 4.0, 12.0)
        assert [(n["start"], n["pitch"], n["length"]) for n in r["note_list"]] == [
            (0.0, 67, 2.0), (2.0, 69, 2.0)]

    def test_patch_change_reads_new_instrument_and_patch(self, saves):
        t2 = saves["E"]["tracks"][1]
        assert (t2["name"], t2["patch"], t2["category"]) == ("808 Bass", "808 Bass", "Bass")
        assert t2["instrument"]["name"] == "Alchemy" and t2["inserts"] == []

    def test_diff_lists_moved_region(self, saves):
        d = pd.diff(saves["B"], saves["D"])
        assert d["changes"] == [{"what": "region moved", "name": "Track 1", "from_track": 2,
                                 "to_track": 2, "from": "3 1", "to": "5 1",
                                 "from_beats": 8.0, "to_beats": 16.0}]
        assert d["summary"] == ["region 'Track 1' moved: track 2, 3 1 -> 5 1"]

    def test_diff_lists_changed_patch(self, saves):
        d = pd.diff(saves["A"], saves["E"])
        whats = {c["what"]: c for c in d["changes"]}
        assert whats["track patch"]["from"] == "Studio Grand" and whats["track patch"]["to"] == "808 Bass"
        assert "Alchemy" in whats["plug-ins"]["added"] and "Piano" in whats["plug-ins"]["removed"]
        assert not any(c["what"].startswith("region") for c in d["changes"])

    def test_diff_added_region_and_identical(self, saves):
        d = pd.diff(saves["A"], saves["B"])
        adds = [c for c in d["changes"] if c["what"] == "region added"]
        assert [(c["track"], c["start"]) for c in adds] == [(2, "3 1")]
        assert pd.diff(saves["B"], saves["B"])["identical"] is True

    def test_summary_lines(self, saves):
        s = saves["E"]["summary"]
        assert s[0] == "100 BPM, 4/4, C major, 2 tracks, 2 regions"
        assert s[2].startswith("2. 808 Bass: 808 Bass | no inserts | Track 2 @ 1 1 (8.0 beats, 1 notes)")


# ── synthetic ProjectData ──────────────────────────────────────────────


def chunk(tag: str, data: bytes, group: int = 0, ident: int = 0, a: int = 0xFFFFFFFF,
          b: int = 0xFFFFFFFF, version: int = 1) -> bytes:
    hdr = struct.pack("<HHHIII", version, group, 0, ident, a, b) + b"\x02\x00\x00\x00\x02\x00"
    assert len(hdr) == 24
    return tag[::-1].encode() + hdr + struct.pack("<Q", len(data)) + data


def pstr(text: str) -> bytes:
    raw = text.encode()
    return struct.pack("<H", len(raw)) + raw + (b"\0" if len(raw) & 1 else b"")


def mseq(ident: int, name: str, length_ticks: int = 0) -> bytes:
    body = bytearray(16) + pstr(name)
    body += bytes(pd.SEQ_LENGTH_AFTER_NAME) + struct.pack("<I", length_ticks) + bytes(40)
    return chunk("MSeq", bytes(body), group=0x17, ident=ident, version=5)


def region_event(kind: int, ticks: int, track: int, seq: int = 0xFFFFFFFF) -> bytes:
    rec = bytearray(pd.REGION_RECORD)
    rec[0] = kind
    struct.pack_into("<I", rec, 4, pd.REGION_ORIGIN + ticks)
    rec[20] = track
    struct.pack_into("<I", rec, 32, seq)
    return bytes(rec)


def note(pos_ticks: int, pitch: int, length_ticks: int, vel: int = 100) -> bytes:
    a = bytearray(16)
    a[0] = 0x90
    struct.pack_into("<I", a, 4, pd.NOTE_ORIGIN + pos_ticks)
    a[11], a[12] = vel, pitch
    b = bytearray(16)
    b[7] = 0x89
    struct.pack_into("<I", b, 12, length_ticks)
    return bytes(a + b)


END = bytes([pd.EVENT_END, 0, 0, 0, 0xFF, 0xFF, 0xFF, 0x3F]) + bytes(8)


def envi(ident: int, name: str, channel: int) -> bytes:
    body = bytearray(158) + pstr(name) + bytes([channel + 1]) + bytes(40)
    return chunk("Envi", bytes(body), group=0x14, ident=ident, version=12)


def plugin(channel: int, slot: int, name: str, kind: int, preset: str = "#Custom#") -> bytes:
    body = bytearray(0x1A8)
    struct.pack_into("<IH", body, 0, 0x1A8, 1)
    body[14:14 + len(preset)] = preset.encode()
    body[118] = kind
    body[120:120 + len(name)] = name.encode()
    return chunk("AuCU", bytes(body), group=0x0E, ident=0x24, a=channel, b=slot, version=4)


def patch(channel: int, slot: int, name: str, category: str) -> bytes:
    body = bytearray(0xC4)
    struct.pack_into("<IH", body, 0, 0xC4, 5)
    body[16:16 + len(name)] = name.encode()
    body[80:80 + len(category)] = category.encode()
    return chunk("AuCU", bytes(body), group=0x0E, ident=0x24, a=channel, b=slot, version=4)


def auco(channel: int, kind: int, index: int) -> bytes:
    body = bytearray(16)
    body[4], body[6] = kind, index
    return chunk("AuCO", bytes(body), group=0x0E, ident=0x24, a=channel, version=7)


def trak(parent: int, index: int, obj: int, ttype: int = 1) -> bytes:
    body = bytearray(57)
    body[0] = ttype
    struct.pack_into("<I", body, 8, obj)
    return chunk("Trak", bytes(body), group=0x17, ident=parent, a=0xFFFFFFFF, b=index, version=5)


def build(tracks: list[tuple[str, int, list]], regions: list[bytes], seqs: list[bytes]) -> bytes:
    """tracks: (name, channel, channel-strip chunks); regions: folder events."""
    out = bytearray(b"#G" + bytes(22))
    out += chunk("Song", b"#G" + bytes(30), version=6)
    for i, (name, ch, units) in enumerate(tracks):
        out += envi(0x9C + 4 * i, name, ch) + auco(ch, 0x43, i)
        for u in units:
            out += u
    out += mseq(pd.ARRANGE_FOLDER_ID, "Song")
    for i in range(len(tracks)):
        out += trak(pd.ARRANGE_FOLDER_ID, i, 0x9C + 4 * i)
    out += trak(pd.ARRANGE_FOLDER_ID, len(tracks), 0x50, ttype=3)       # hidden output track
    out += chunk("EvSq", b"".join(regions) + END, group=0x17, ident=pd.ARRANGE_FOLDER_ID)
    for s in seqs:
        out += s
    return bytes(out)


def midi_region(ident: int, name: str, length_ticks: int, notes: list[bytes]) -> bytes:
    return mseq(ident, name, length_ticks) + chunk("EvSq", b"".join(notes) + END, group=0x17,
                                                   ident=ident)


class TestSynthetic:
    def test_odd_length_names_are_padded(self):
        blob = build([("SoCal", 5, [plugin(5, 2, "Drum Kit", 0), patch(5, 3, "SoCal", "Drum Kit")])],
                     [region_event(0x20, 0, 1, 0x18)],
                     [midi_region(0x18, "Drums", 4 * 3840, [note(0, 36, 240)])])
        d = pd.decode(blob)
        t = d["tracks"][0]
        assert (t["name"], t["channel"], t["patch"]) == ("SoCal", 5, "SoCal")
        assert t["regions"][0]["length_beats"] == 16.0 and t["regions"][0]["name"] == "Drums"

    def test_plugin_kinds_and_presets(self):
        units = [plugin(5, 2, "Alchemy", 0), plugin(5, 3, "Arpeggiator", 1),
                 plugin(5, 4, "Channel EQ", 2), plugin(5, 5, "ChromaVerb", 2, "Hall.pst"),
                 patch(5, 6, "Big Pad", "Synth")]
        t = pd.decode(build([("Big Pad", 5, units)], [], []))["tracks"][0]
        assert t["instrument"] == {"name": "Alchemy", "preset": None, "kind": "instrument"}
        assert [p["name"] for p in t["midi_fx"]] == ["Arpeggiator"]
        assert [(p["name"], p["preset"]) for p in t["inserts"]] == [("Channel EQ", None),
                                                                     ("ChromaVerb", "Hall")]

    def test_hidden_track_dropped_and_positions_in_6_8(self):
        blob = build([("Keys", 5, [])], [region_event(0x20, 2 * 2880, 1, 0x18)],
                     [midi_region(0x18, "Keys", 2880, [note(0, 60, 960), note(1440, 64, 480)])])
        d = pd.decode(blob, time_signature="6/8", with_notes=True)
        assert len(d["tracks"]) == 1
        r = d["tracks"][0]["regions"][0]
        assert (r["start_beats"], r["start"], r["length_beats"]) == (6.0, "3 1", 3.0)
        assert [(n["start"], n["pitch"]) for n in r["note_list"]] == [(0.0, 60), (1.5, 64)]

    def test_rejects_non_projectdata_and_truncation(self):
        with pytest.raises(ValueError, match="#G"):
            pd.read_chunks(b"bplist00")
        blob = build([("Keys", 5, [])], [], [])
        with pytest.raises(ValueError):
            pd.read_chunks(blob[:-5])

    def test_missing_arrange_folder(self):
        blob = b"#G" + bytes(22) + chunk("Song", bytes(8), version=6)
        with pytest.raises(ValueError, match="arrange folder"):
            pd.decode(blob)


class TestBarBeat:
    @pytest.mark.parametrize("q,sig,text", [(0.0, "4/4", "1 1"), (8.0, "4/4", "3 1"),
                                            (9.0, "4/4", "3 2"), (6.0, "6/8", "3 1"),
                                            (6.5, "6/8", "3 2"), (1.25, "4/4", "1 2.25")])
    def test_positions(self, q, sig, text):
        assert pd.bar_beat(q, sig) == text


class TestDiffRules:
    def _e(self, tracks):
        return {"project": "x", "tempo_bpm": 100, "time_signature": "4/4", "key": "C major",
                "sample_rate": 44100, "tracks": tracks}

    def _t(self, i, regions, patch="P", inserts=()):
        return {"index": i, "name": f"T{i}", "kind": "instrument", "patch": patch,
                "category": "c", "instrument": {"name": "Inst", "preset": None},
                "midi_fx": [], "inserts": [{"name": n, "preset": None} for n in inserts],
                "regions": regions}

    def _r(self, name, start, length=4.0, content="h"):
        return {"kind": "midi", "name": name, "content": content, "start_beats": start,
                "start": pd.bar_beat(start, "4/4"), "length_beats": length}

    def test_moved_across_tracks_resized_removed_added(self):
        a = self._e([self._t(1, [self._r("A", 0), self._r("B", 4)]), self._t(2, [])])
        b = self._e([self._t(1, [self._r("B", 4, 8.0)]),
                     self._t(2, [self._r("A", 8), self._r("C", 0, content="z")])])
        lines = pd.diff(a, b)["summary"]
        assert "region 'A' moved: track 1 -> 2, 1 1 -> 3 1" in lines
        assert "region 'B' on track 1 resized: 4.0 -> 8.0 beats" in lines
        assert "region added: 'C' on track 2 at 1 1" in lines

    def test_edited_region_is_removed_plus_added(self):
        a = self._e([self._t(1, [self._r("A", 0, content="h1")])])
        b = self._e([self._t(1, [self._r("A", 0, content="h2")])])
        whats = [c["what"] for c in pd.diff(a, b)["changes"]]
        assert whats == ["region removed", "region added"]

    def test_tempo_track_and_insert_changes(self):
        a = self._e([self._t(1, [], inserts=("Channel EQ",))])
        b = dict(self._e([self._t(1, [], inserts=("Channel EQ", "Compressor")),
                          self._t(2, [])]), tempo_bpm=92)
        lines = pd.diff(a, b)["summary"]
        assert lines[0] == "tempo_bpm: 100 -> 92"
        assert "track 1 plug-ins: +Compressor" in lines
        assert "track added: 2. T2 (P)" in lines


def aurg(ident: int, name: str, samples: int) -> bytes:
    body = bytearray(74) + pstr(name) + bytes(40)
    struct.pack_into("<I", body, 22, samples)
    return chunk("AuRg", bytes(body), group=0x0B, ident=ident, version=3)


def audio_event(ticks: int, track: int, aurg_id: int) -> bytes:
    rec = bytearray(region_event(0x24, ticks, track))
    struct.pack_into("<I", rec, pd.AUDIO_REGION_ID_AT, aurg_id)
    return bytes(rec)


class TestAudioRegions:
    def test_region_names_its_audio_by_id_not_file_order(self):
        """Concrete Proof 2026-12-10: Logic stored the bar-45 loop's AuRg (id 0) before the
        bar-1 loop's (id 4); pairing by order swapped the names, and a u16 length read 1.49 beats
        for an 8-bar loop."""
        blob = bytearray(build([("Audio 1", 5, [])],
                               [audio_event(0, 1, 4), audio_event(44 * 3840, 1, 0)], []))
        blob += aurg(0, "Sundays Child Synth 01", 962182) + aurg(4, "Brooklyn Sax 01", 232616)
        d = pd.decode(bytes(blob), tempo_bpm=88.0, sample_rate=44100)
        regs = d["tracks"][0]["regions"]
        assert [(r["start"], r["name"]) for r in regs] == [("1 1", "Brooklyn Sax 01"),
                                                           ("45 1", "Sundays Child Synth 01")]
        assert regs[1]["length_beats"] == 32.0


class TestDiffPairing:
    def _e(self, names):
        return {"project": "x", "tempo_bpm": 100, "time_signature": "4/4", "key": "C major",
                "sample_rate": 44100,
                "tracks": [{"index": i, "name": n, "kind": "instrument", "patch": n, "category": None,
                            "midi_fx": [], "inserts": [], "regions": []}
                           for i, n in names]}

    def test_inserted_kit_does_not_make_every_later_track_changed(self):
        """Concrete Proof 2026-12-10: a Track Stack (kit + pads) inserted at 4 renumbered the 26
        tracks below it, and the by-number diff called all of them renamed and re-patched."""
        a = self._e([(1, "Bass"), (2, "Keys"), (3, "Strings"), (4, "Kit"), (5, "Kick"), (6, "Audio 1")])
        b = self._e([(1, "Bass"), (2, "Keys"), (3, "Trap"), (4, "Hat"), (5, "Strings"), (6, "Kit"),
                     (7, "Kick"), (8, "Audio 1"), (9, "Vibes")])
        d = pd.diff(a, b)
        assert {c["what"] for c in d["changes"]} == {"track added", "track renumbered"}
        assert [c["name"] for c in d["changes"] if c["what"] == "track added"] == ["Trap", "Hat", "Vibes"]
        assert d["summary"][-1].startswith("4 track(s) renumbered")

    def test_sound_load_renames_in_place(self):
        a = self._e([(1, "Studio Grand"), (2, "Bass")])
        b = self._e([(1, "Vibraphone"), (2, "Bass")])
        assert pd.diff(a, b)["summary"] == ["track 1 name: Studio Grand -> Vibraphone",
                                           "track 1 patch: Studio Grand -> Vibraphone"]

    def test_renamed_track_among_same_names_keeps_its_place(self):
        """E2E: three "Studio Grand" tracks, the middle one loaded with 808 Bass."""
        a = self._e([(1, "Studio Grand"), (2, "Studio Grand"), (3, "Studio Grand")])
        b = self._e([(1, "Studio Grand"), (2, "808 Bass"), (3, "Studio Grand")])
        assert [(c["what"], c["track"]) for c in pd.diff(a, b)["changes"]] == [
            ("track name", 2), ("track patch", 2)]
