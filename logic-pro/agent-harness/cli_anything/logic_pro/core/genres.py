"""Genre profiles (ROADMAP C5): curated YAML, checked against the installed library.

A profile (``cli_anything/logic_pro/genres/<name>.yaml``) names what a genre needs: tempo range
and swing, Session Player styles, kit and patch candidates per part (in order of preference),
Apple Loop queries, Step Sequencer patterns, the progression-bank genre, an arrangement template
and a mix balance. Names are only *candidates*: ``resolve`` looks every one up in the sound
catalogue (C1) and keeps only items that exist and are complete in the installed Logic; the rest
are reported as unavailable with the reason. Library statistics (loop tempo and key per genre,
Session Player default kit and tempo) are read from the catalogue at the same time.
"""

from __future__ import annotations

import json
import os
import re
import statistics
from pathlib import Path

import yaml

from cli_anything.logic_pro.core import catalog, theory

PROFILE_DIR = Path(__file__).resolve().parent.parent / "genres"
PART_TYPES = {"drums": ("kit",), "bass": ("patch",), "keys": ("patch",), "lead": ("patch",),
              "pad": ("patch",), "pluck": ("patch",), "strings": ("patch",), "guitar": ("patch",),
              "fx": ("patch",), "motif": ("patch",), "counter": ("patch",)}
REQUIRED_PARTS = ("drums", "bass")
REQUIRED_KEYS = ("name", "title", "tempo", "parts", "loops", "progressions", "arrangement", "mix")


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _load(path: Path) -> dict:
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    missing = [k for k in REQUIRED_KEYS if k not in data]
    if missing:
        raise ValueError(f"{path.name}: missing {missing}")
    t = data["tempo"]
    if not (isinstance(t, dict) and t.get("min") and t.get("max") and t["min"] <= t.get("default", t["min"]) <= t["max"]):
        raise ValueError(f"{path.name}: tempo needs min <= default <= max")
    unknown = [p for p in data["parts"] if p not in PART_TYPES]
    if unknown:
        raise ValueError(f"{path.name}: unknown parts {unknown}; use {sorted(PART_TYPES)}")
    data["_file"] = str(path)
    return data


def all_profiles(directory: Path | None = None) -> list[dict]:
    return [_load(p) for p in sorted((directory or PROFILE_DIR).glob("*.yaml"))]


def load_profile(name: str, directory: Path | None = None) -> dict:
    """A profile by name or alias ('boom-bap', 'Boom Bap', 'boombap')."""
    want = {_slug(name), _slug(name).replace("-", "")}
    profiles = all_profiles(directory)
    for p in profiles:
        names = {_slug(p["name"])} | {_slug(a) for a in p.get("aliases", [])}
        if want & (names | {n.replace("-", "") for n in names}):
            return p
    raise LookupError(f"No genre profile {name!r}; available: {[p['name'] for p in profiles]}")


def list_profiles(directory: Path | None = None) -> list[dict]:
    return [{"name": p["name"], "title": p["title"], "tempo": p["tempo"], "swing": p.get("swing", 50),
             "aliases": p.get("aliases", [])} for p in all_profiles(directory)]


# ── resolution against the installed library ───────────────────────────


def _lookup(con, name: str, types: tuple[str, ...]) -> dict | None:
    rows = con.execute(
        f"select id, type, name, category, complete, extra from items where lower(name) = lower(?) "
        f"and type in ({','.join('?' * len(types))}) order by complete desc", (name, *types)).fetchall()
    if not rows:
        return None
    rid, typ, nm, cat, complete, extra = rows[0]
    return {"id": rid, "type": typ, "name": nm, "category": cat, "complete": bool(complete),
            "extra": json.loads(extra) if extra else {}}


def _resolve_part(con, part: str, candidates: list[str]) -> dict:
    types = PART_TYPES.get(part) or PART_TYPES[part.split()[-1]]   # "asked keys": a brief's word
    resolved, unavailable = [], []
    for name in candidates:
        hit = _lookup(con, name, types)
        if hit is None:
            unavailable.append({"name": name, "reason": f"not in the installed library (as {'/'.join(types)})"})
        elif not hit["complete"]:
            unavailable.append({"name": name, "reason": "incomplete: samples missing (loading it can block "
                                                        "Logic for minutes, LOGIC.md hazard 13)"})
        elif part != "drums" and not (hit["category"] or "").startswith("Instrument/"):
            unavailable.append({"name": name, "reason": f"not an instrument patch ({hit['category']})"})
        else:
            row = {"name": hit["name"], "id": hit["id"], "category": hit["category"]}
            if hit["type"] == "kit":
                row["engine"] = hit["extra"].get("engine")
                row["session_player_styles"] = hit["extra"].get("session_player_styles", [])
            resolved.append(row)
    return {"resolved": resolved, "unavailable": unavailable}


def _resolve_loops(query: dict, db_path, examples: int) -> dict:
    res = catalog.search(query.get("text", ""), types=["loop"], genre=query.get("genre"),
                         instrument=query.get("instrument"), key=query.get("key"), bpm=query.get("bpm"),
                         loop_kind=query.get("kind"), limit=examples, db_path=db_path)
    return {"query": query, "total": res["total"],
            "examples": [{"name": r["name"], "key": r.get("key"), "tempo": r.get("tempo"),
                          "kind": r.get("loop_kind"), "path": r.get("path")} for r in res["results"]]}


def _loop_stats(con, genre: str) -> dict:
    """Tempo and key statistics of the genre's loops, matched as ``catalog.search`` matches them
    (a genre with a parent, e.g. trap -> hip hop, also counts the parent's loops)."""
    g = catalog.canonical_genre(genre)
    parent = catalog.GENRES.get(g, {}).get("parent")
    pats = [f"%,{g},%"] + ([f"%,{parent},%"] if parent else [])
    rows = con.execute("select tempo, key_pc, scale from items where type = 'loop' and ("
                       + " or ".join(["(',' || genres || ',') like ?"] * len(pats)) + ")", pats).fetchall()
    tempos = sorted(t for t, _, _ in rows if t)
    keys: dict[str, int] = {}
    for _, pc, scale in rows:
        if pc is not None:
            k = f"{theory.note_name(pc)} {scale}" if scale else theory.note_name(pc)
            keys[k] = keys.get(k, 0) + 1
    out = {"genre": g, "loops": len(rows), "includes_parent": parent}
    if tempos:
        q = statistics.quantiles(tempos, n=4) if len(tempos) >= 4 else [tempos[0], tempos[len(tempos) // 2], tempos[-1]]
        out["tempo"] = {"median": statistics.median(tempos), "q1": q[0], "q3": q[-1]}
    out["top_keys"] = [k for k, _ in sorted(keys.items(), key=lambda kv: -kv[1])[:5]]
    return out


def _session_players(con, styles: list[str]) -> list[dict]:
    out = []
    for style in styles:
        rows = con.execute("select name, extra from items where type = 'session_player' and lower(name) = lower(?)",
                           (style,)).fetchall()
        if not rows:
            out.append({"style": style, "available": False})
            continue
        for name, extra in rows:
            e = json.loads(extra) if extra else {}
            patch = (e.get("default_patch") or "")
            out.append({"style": name, "available": True, "player": e.get("player_type"),
                        "default_tempo": e.get("default_tempo"),
                        "default_sound": os.path.splitext(os.path.basename(patch))[0] or None})
    return out


def resolve(profile: dict, db_path=None, examples: int = 5) -> dict:
    """The profile with every candidate checked against the installed library."""
    con = catalog._open(db_path)
    try:
        parts = {part: _resolve_part(con, part, names or []) for part, names in profile["parts"].items()}
        pattern_rows = {p: _lookup(con, p, ("pattern",)) for p in profile.get("patterns", [])}
        stats = _loop_stats(con, profile.get("loop_genre", profile["name"]))
        players = _session_players(con, profile.get("session_players", []))
    finally:
        con.close()
    loops = [_resolve_loops(q, db_path, examples) for q in profile["loops"]]
    progs = theory.progressions(profile["progressions"]) if profile.get("progressions") else []
    missing_required = [p for p in REQUIRED_PARTS if p in parts and not parts[p]["resolved"]]
    return {
        "name": profile["name"], "title": profile["title"], "aliases": profile.get("aliases", []),
        "tempo": profile["tempo"], "swing": profile.get("swing", 50), "key": profile.get("key", {}),
        "session_players": players,
        "parts": parts,
        "loops": loops,
        "patterns": {"resolved": [p for p, r in pattern_rows.items() if r],
                     "unavailable": [p for p, r in pattern_rows.items() if not r]},
        "progressions": progs,
        "arrangement": profile["arrangement"],
        "mix": profile["mix"],
        "library": stats,
        "ok": not missing_required and all(lp["total"] > 0 for lp in loops),
        "missing_required": missing_required,
        "file": profile.get("_file"),
    }
