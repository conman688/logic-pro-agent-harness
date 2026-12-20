"""H5, H5b: the motif leaves room for its answer, and two takes of a hook that differ in one
decision are built, levelled and named so a listener cannot tell which is which."""
import copy
import wave

import numpy as np
import pytest
import yaml

from cli_anything.logic_pro.core import audition, song

BASE = {"title": "Two Takes", "genre": "rnb", "tempo": 78.0, "key": "E minor", "seed": 1,
        "progression": "i9 bVImaj7 iv9 V7", "swing": 56.0,
        "sections": [{"name": "verse", "bars": 8}, {"name": "hook", "bars": 8}],
        "parts": [{"name": "Drums", "role": "drums", "sound": ["Kit"]},
                  {"name": "Bass", "role": "bass", "sound": ["Bass"], "play": ["hook"]},
                  {"name": "Keys", "role": "keys", "sound": ["EP"]},
                  {"name": "Motif", "role": "motif", "sound": ["Bells"]},
                  {"name": "Counter", "role": "counter", "sound": ["Flute"], "play": ["hook"]},
                  {"name": "Swell", "role": "fx", "effect": "swell", "sound": ["Cymbal Swell"]}]}


def spec(**kw):
    s = copy.deepcopy(BASE)
    s.update(kw)
    return song.validate(s)


def notes(s, role):
    return song.part_notes(s, next(p for p in s["parts"] if p["role"] == role))


def under(s):
    """Counter notes that start while a motif note sounds."""
    motif = notes(s, "motif")
    return [c for c in notes(s, "counter")
            if any(m.start <= c.start < m.start + m.length for m in motif)]


class TestAnswerWindow:
    @pytest.mark.parametrize("seed", range(1, 13))
    def test_the_motif_lets_go_before_every_answer(self, seed):
        layered, answer = spec(seed=seed), spec(seed=seed, phrasing="answer")
        assert under(layered)                              # what the blueprint measured: 28 of 28
        assert under(answer) == []
        assert notes(answer, "counter") == notes(layered, "counter")     # the reply is whole
        assert len(notes(answer, "motif")) >= len(notes(layered, "motif")) / 2

    def test_the_call_keeps_its_first_bar_and_its_tune(self):
        a, b = notes(spec(phrasing="answer"), "motif"), notes(spec(), "motif")
        assert {(n.start, n.pitch) for n in a} < {(n.start, n.pitch) for n in b}
        for bar in range(8, 16):        # every bar of the hook still opens as it did
            head = lambda ns: [(n.start, n.pitch) for n in ns if 4 * bar <= n.start < 4 * bar + 1]
            assert head(a) == head(b) != []

    def test_a_section_without_the_counter_keeps_the_whole_motif(self):
        verse = lambda s: [n for n in notes(s, "motif") if n.start < 32]
        assert [(n.start, n.length) for n in verse(spec(phrasing="answer"))] == \
            [(n.start, n.length) for n in verse(spec())]

    def test_layered_is_what_a_song_without_the_choice_plays(self):
        assert notes(spec(phrasing="layered"), "motif") == notes(spec(), "motif")

    def test_another_word_is_refused(self):
        with pytest.raises(ValueError, match="phrasing"):
            spec(phrasing="polite")


class TestTakes:
    def test_two_takes_differ_only_in_the_named_decision(self):
        made = audition.takes(spec(), "phrasing", ["answer", "layered"])
        assert {t["spec"]["phrasing"] for t in made["takes"]} == {"answer", "layered"}
        assert made["changed"] == ["Motif"]
        assert made["fixed"] == ["Drums", "Bass", "Keys", "Counter"]      # no lift to swell into
        a, b = (t["spec"] for t in made["takes"])
        for role in ("drums", "bass", "keys", "counter"):
            assert notes(a, role) == notes(b, role)
        assert all(song.total_bars(t["spec"]) == 8 for t in made["takes"])

    def test_the_names_do_not_give_the_choice_away(self):
        made = audition.takes(spec(), "phrasing", ["answer", "layered"])
        assert [t["name"] for t in made["takes"]] == ["Two Takes A", "Two Takes B"]
        orders = {tuple(t["value"] for t in audition.takes(
            spec(title=f"Song {k}"), "phrasing", ["answer", "layered"])["takes"]) for k in range(12)}
        assert len(orders) == 2                                           # A is not always the same
        assert made == audition.takes(spec(), "phrasing", ["answer", "layered"])

    def test_a_choice_that_changes_nothing_is_refused(self):
        s = spec()
        s["parts"] = [p for p in s["parts"] if p["role"] != "counter"]
        with pytest.raises(ValueError, match="same notes"):
            audition.takes(s, "phrasing", ["answer", "layered"])

    def test_a_section_the_song_lacks_and_an_unknown_choice_are_refused(self):
        with pytest.raises(ValueError, match="section"):
            audition.takes(spec(), "phrasing", ["answer", "layered"], section="drop")
        with pytest.raises(ValueError, match="vary"):
            audition.takes(spec(), "tempo", [78, 90])
        with pytest.raises(ValueError, match="two"):
            audition.takes(spec(), "phrasing", ["answer", "answer"])


def _wav(path, level, width=3, seconds=1.0):
    t = np.arange(int(44100 * seconds)) / 44100
    x = np.column_stack([level * np.sin(2 * np.pi * 220 * t), level / 2 * np.sin(2 * np.pi * 330 * t)])
    full = 2 ** (8 * width - 1) - 1
    raw = np.round(x * full).astype("<i4").reshape(-1, 1).view("u1")[:, :width].tobytes()
    with wave.open(str(path), "wb") as w:
        w.setparams((2, width, 44100, 0, "NONE", ""))
        w.writeframes(raw)


class TestLevels:
    @pytest.mark.parametrize("width", [2, 3])
    def test_the_louder_take_comes_down_to_the_quieter(self, tmp_path, width):
        _wav(tmp_path / "a.wav", 0.5, width)
        _wav(tmp_path / "b.wav", 0.25, width)
        out = [tmp_path / "A.wav", tmp_path / "B.wav"]
        gains = audition.match_levels([tmp_path / "a.wav", tmp_path / "b.wav"], out)
        assert gains == [pytest.approx(-6.02, abs=0.02), 0.0]
        levels = [audition.rms_db(p) for p in out]
        assert abs(levels[0] - levels[1]) < 0.01
        with wave.open(str(out[0])) as w:
            assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (2, width, 44100)

    def test_a_silent_take_is_refused(self, tmp_path):
        _wav(tmp_path / "a.wav", 0.5)
        _wav(tmp_path / "b.wav", 0.0)
        with pytest.raises(ValueError, match="silent"):
            audition.match_levels([tmp_path / "a.wav", tmp_path / "b.wav"],
                                  [tmp_path / "A.wav", tmp_path / "B.wav"])


class TestRun:
    def _fake_build(self, monkeypatch, ok=True):
        built = []

        def build(session, s, out, **kw):
            from pathlib import Path
            Path(out).mkdir(parents=True)
            built.append((s, out))
            path = Path(out) / "mix.wav"
            _wav(path, 0.5 if len(built) == 1 else 0.4)
            return {"ok": ok, "verification": "verified", "problems": [] if ok else ["verification failed"],
                    "bounce": {"path": str(path)}, "report": str(Path(out) / "report.json")}
        monkeypatch.setattr(song, "build", build)
        return built

    def test_the_takes_are_built_levelled_and_the_key_kept_apart(self, tmp_path, monkeypatch):
        built = self._fake_build(monkeypatch)
        out = tmp_path / "audition"
        r = audition.run(None, spec(), str(out), "phrasing", ["answer", "layered"])
        assert r["ok"] and len(built) == 2
        assert [p.name for p in sorted(out.glob("*.wav"))] == ["Two Takes A.wav", "Two Takes B.wav"]
        shown = str(r)
        assert "'answer'" not in shown and "'layered'" not in shown       # said in the key only
        key = yaml.safe_load(open(r["key"]))
        assert {key["takes"]["A"], key["takes"]["B"]} == {"answer", "layered"}
        assert key["decision"] == "phrasing" and key["changed"] == ["Motif"]
        assert set(key["listener"]) == {"keep", "emotion", "where", "words", "next"}
        assert not any(key["listener"].values())

    def test_an_unrecorded_drummer_is_recorded_once_for_both_takes(self, tmp_path, monkeypatch):
        from cli_anything.logic_pro.core import drummer
        from cli_anything.logic_pro.tests.test_drums import fake_performance
        monkeypatch.setattr(drummer, "cache_dir", lambda: tmp_path / "cache")
        recorded = []

        def harvest(session, style, tempo):
            recorded.append((style, tempo))
            drummer.save(fake_performance(style, tempo))
        monkeypatch.setattr(drummer, "harvest", harvest)
        built = self._fake_build(monkeypatch)
        s = spec()
        s["parts"][0].update(source="drummer", style="Modern R&B")
        assert audition.run(None, s, str(tmp_path / "x"), "phrasing", ["answer", "layered"])["ok"]
        assert recorded == [("Modern R&B", 78.0)]
        a, b = (take["parts"][0]["performance"] for take, _ in built)
        assert a == b

    def test_a_failed_take_is_not_offered(self, tmp_path, monkeypatch):
        self._fake_build(monkeypatch, ok=False)
        r = audition.run(None, spec(), str(tmp_path / "x"), "phrasing", ["answer", "layered"])
        assert not r["ok"] and "verification failed" in str(r["problems"])
        assert not list((tmp_path / "x").glob("*.wav"))

    def test_a_folder_in_use_is_left_alone(self, tmp_path, monkeypatch):
        self._fake_build(monkeypatch)
        (tmp_path / "notes.txt").write_text("mine")
        with pytest.raises(FileExistsError):
            audition.run(None, spec(), str(tmp_path), "phrasing", ["answer", "layered"])

    def test_the_command(self, tmp_path, monkeypatch):
        from click.testing import CliRunner

        from cli_anything.logic_pro import logic_pro_cli
        self._fake_build(monkeypatch)
        song.save_spec(spec(), str(tmp_path / "s.yaml"))
        r = CliRunner().invoke(logic_pro_cli.cli, [
            "--json", "song", "audition", str(tmp_path / "s.yaml"), "--vary",
            "phrasing=answer,layered", "--out", str(tmp_path / "out")])
        assert r.exit_code == 0, r.output
        assert "layered" not in r.output and (tmp_path / "out" / "Two Takes key.yaml").exists()
