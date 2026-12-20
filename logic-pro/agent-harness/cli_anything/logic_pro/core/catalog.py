"""Sound catalogue: one searchable index over Logic Pro's installed library.

Read-only crawl of what Logic ships (measured on Logic Pro 11.2.2, see LOGIC.md):

* patches      -- Logic 12: ``Logic Pro Library.bundle/Patches`` (what the Library pane lists;
                  see ``default_sources``); Logic 11: ``Logic Pro.app/Contents/Resources/Patches/{Instrument,Audio,Aux,Output}``
                  ``.patch`` bundles (``data.plist``; optional tags/metadata plists).
                  Drum Machine Designer / Drum Kit Designer / Producer kits are typed
                  ``kit`` (with a pad map), single DMD pieces ``kit_piece``.
* completeness -- ``~/Library/Caches/com.apple.musicapps/Logic/PatchesFileChecksV1000``
                  (Logic's own cache), falling back to checking ``FileChecks`` files.
* loops        -- ``~/Music/Audio Music Apps/Databases/LogicLoopsDatabaseV11.db`` (12; V10 on 11)
                  (Logic's SQLite loop index), opened read-only/immutable.
* session players -- ``GI/SessionPlayer.glibb/genreCharacterMap.plist``: style ->
                  default kit/patch + tempo (also used to give kits their genres).
* step-sequencer patterns, project templates / Live Loops grids, plug-in presets.

Nothing under Logic's folders is ever written. The catalogue is a harness-owned
SQLite file (``~/.cli-anything-logic-pro/catalog.db``) with an FTS5 index, rebuilt
when its sources change.
"""

from __future__ import annotations

import json
import os
import plistlib
import re
import sqlite3
import tempfile
import time
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path

CATALOG_VERSION = 3  # 2: Logic 12 library bundle + V11 loop index; 3: bundle-aware completeness
LOGIC_RESOURCES = "/Applications/Logic Pro.app/Contents/Resources"

PITCH_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
_FLATS = {"DB": 1, "EB": 3, "GB": 6, "AB": 8, "BB": 10, "CB": 11, "FB": 4}
LOOP_SCALES = {0: None, 1: "minor", 2: "major", 3: "neither", 4: "both"}  # verified vs CAF metadata
ITEM_TYPES = ("kit", "patch", "loop", "session_player", "pattern", "kit_piece", "template", "preset")

# Canonical genres -> how each source expresses them. Loop genres are the exact
# labels in Logic's loop database; terms match names/tags; styles are Session
# Player style names whose default kit/patch inherits the genre. A sub-genre
# ("parent") claims only what clearly belongs to it; a search for it also returns
# the parent's loops, since Logic's loop database has no sub-genre labels.
GENRES: dict[str, dict] = {
    "hip hop": {"loops": ["Hip Hop", "Hip Hop/RnB", "Hip Hop/R&B", "Urban"],
                "terms": ["hip hop", "hip-hop", "boom bap", "trap", "crate", "dusty"],
                "styles": ["Trap", "Modern Hip Hop", "Boom Bap", "Electro Trap"]},
    "boom bap": {"parent": "hip hop", "loops": ["Vintage Breaks"],
                 "terms": ["boom bap", "dusty", "crate", "golden era", "breaks"],
                 "styles": ["Boom Bap"]},
    "trap": {"parent": "hip hop", "loops": [], "terms": ["trap", "808", "drill"],
             "styles": ["Trap", "Electro Trap"]},
    "lofi": {"loops": ["Chillwave"], "terms": ["lo-fi", "lofi", "lo fi", "cassette", "tape", "dusty"],
             "tags": ["LoFi", "Chill"]},
    "r&b": {"loops": ["Modern RnB", "Hip Hop/RnB", "Hip Hop/R&B", "Urban"],
            "terms": ["r&b", "rnb", "neo soul", "soul", "slow jam", "motown"],
            "styles": ["Modern R&B", "Neo Soul", "Modern Motown"]},
    "house": {"loops": ["House", "Deep House", "Tech House", "Bass House", "Electro House"],
              "terms": ["house", "ibiza"],
              "styles": ["Modern House", "Tech House"]},
    "techno": {"loops": ["Techno", "Tech House"], "terms": ["techno", "909", "industry", "industrial"],
               "styles": ["Tech House"]},
    "edm": {"loops": ["Electronic/Dance", "Electro House", "Future Bass", "Dubstep", "Electronic"],
            "terms": ["edm", "big room", "festival", "drop", "dubstep", "future bass", "riddim"],
            "styles": ["Big Room EDM", "Dubstep", "Electro Trap"]},
    "electronic": {"loops": ["Electronic/Dance", "Electronic", "Electronic Pop", "Electro House",
                             "Future Bass", "Dubstep", "Techno", "Tech House", "House", "Deep House",
                             "Bass House", "Chillwave"],
                   "terms": ["electronic", "synthwave", "synthpop"],
                   "tags": ["Electronic Music"], "styles": ["Synthpop", "Modern 80s"]},
    "pop": {"loops": ["Electronic Pop", "Reggaeton Pop", "Indie"], "terms": ["pop"],
            "tags": ["Pop"], "styles": ["Pop Rock", "Pop Songwriter", "Synthpop", "Indie Pop", "Pop"]},
    "rock": {"loops": ["Rock/Blues", "Indie"], "terms": ["rock", "garage", "punk", "britpop"],
             "tags": ["Rock"], "styles": ["Pop Rock", "Retro Rock", "Hard Rock", "Punk Rock",
                                          "Psychedelic Rock", "Garage Rock", "Indie Rock"]},
    "funk": {"loops": ["Funk"], "terms": ["funk", "disco", "slap"],
             "styles": ["Funk Rock", "Funky Songwriter", "Disco Slap", "Indie Disco"]},
    "jazz": {"loops": ["Jazz"], "terms": ["jazz", "brush", "speakeasy", "upright"],
             "styles": ["Roots Brush", "Pop Brush", "Roots Upright"]},
    "reggaeton": {"loops": ["Reggaeton Pop"], "terms": ["reggaeton", "dembow", "latin"],
                  "styles": ["Latin"]},
    "cinematic": {"loops": ["Orchestral", "Cinematic/New Age"],
                  "terms": ["cinematic", "orchestral", "epic", "score"], "tags": ["Cinematic"]},
    "ambient": {"loops": ["Chillwave", "Cinematic/New Age", "Experimental"],
                "terms": ["ambient", "atmos", "soundscape", "drone"], "tags": ["Ambient"]},
    "world": {"loops": ["World/Ethnic", "Chinese Traditional"], "terms": ["world", "ethnic"]},
    "country": {"loops": ["Country/Folk"], "terms": ["country", "folk", "roots", "bluegrass"],
                "styles": ["Roots Songwriter", "Roots Upright"]},
    "songwriter": {"loops": ["Indie", "Country/Folk"], "terms": ["songwriter"],
                   "styles": ["Funky Songwriter", "Pop Songwriter", "Experimental Songwriter",
                              "Roots Songwriter", "60s Songwriter", "Songwriter"]},
}
GENRE_ALIASES = {"hiphop": "hip hop", "hip-hop": "hip hop", "boombap": "boom bap", "lo-fi": "lofi",
                 "lo fi": "lofi", "rnb": "r&b", "randb": "r&b", "neo soul": "r&b", "soul": "r&b",
                 "deep house": "house", "tech house": "house", "dance": "edm", "dubstep": "edm",
                 "orchestral": "cinematic", "film": "cinematic", "latin": "reggaeton",
                 "dembow": "reggaeton", "folk": "country", "synthpop": "electronic"}


def canonical_genre(name: str) -> str:
    key = name.strip().lower()
    key = GENRE_ALIASES.get(key, key)
    if key not in GENRES:
        raise ValueError(f"Unknown genre {name!r}; known: {sorted(GENRES)} (aliases: {sorted(GENRE_ALIASES)})")
    return key


# ── sources ────────────────────────────────────────────────────────────


@dataclass
class Sources:
    patch_roots: list[tuple[str, str]]          # (root, owner) e.g. (".../Patches", "factory")
    filechecks: str | None
    loops_db: str | None
    session_map: str | None
    pattern_roots: list[str]
    template_roots: list[str]
    preset_roots: list[tuple[str, str]]          # (root, owner)
    library_link: str | None = None              # /Library/Application Support/Logic

    def fingerprint(self) -> dict:
        def m(p):
            try:
                return int(os.stat(p).st_mtime) if p else None
            except OSError:
                return None
        return {"version": CATALOG_VERSION,
                "patches": [m(r) for r, _ in self.patch_roots],
                "filechecks": m(self.filechecks), "loops_db": m(self.loops_db),
                "session_map": m(self.session_map),
                "patterns": [m(r) for r in self.pattern_roots],
                "templates": [m(r) for r in self.template_roots],
                "presets": [m(r) for r, _ in self.preset_roots]}


LIBRARY_BUNDLE_NAME = "Logic Pro Library.bundle"


def find_library_bundle(loops_db: str | None, legacy_link: str | None = None) -> str | None:
    """Locate Logic 12's sound library bundle (``Logic Pro Library.bundle``), or None.

    No preference names it (checked 2026-12-09); Logic's own V11 loop index does: every
    loop's ``fileURL`` points into the bundle. Fallbacks: next to the 11.x library folder
    (its symlink target), then the default ``/Library/Application Support``.
    """
    from urllib.parse import unquote, urlparse
    if loops_db and os.path.isfile(loops_db):
        try:
            con = sqlite3.connect(f"file:{loops_db}?immutable=1", uri=True)
            try:
                row = con.execute("select fileURL from Loops where fileURL like ? limit 1",
                                  (f"%{LIBRARY_BUNDLE_NAME.replace(' ', '%20')}%",)).fetchone()
            finally:
                con.close()
        except sqlite3.Error:
            row = None
        if row and row[0]:
            path = unquote(urlparse(row[0]).path)
            head = path.split(LIBRARY_BUNDLE_NAME)[0] + LIBRARY_BUNDLE_NAME
            if os.path.isdir(head):
                return head
    candidates = []
    if legacy_link:
        candidates.append(os.path.join(os.path.dirname(os.path.realpath(legacy_link)), LIBRARY_BUNDLE_NAME))
    candidates.append(f"/Library/Application Support/{LIBRARY_BUNDLE_NAME}")
    return next((c for c in candidates if os.path.isdir(c)), None)


def default_sources(resources: str = LOGIC_RESOURCES) -> Sources:
    """Where the installed Logic keeps its library.

    Logic 12 lists the patches of ``Logic Pro Library.bundle`` in its Library pane, not the
    ones left in the app's ``Resources/Patches`` (measured: "Throaty Clavinet", app only,
    gives 0 rows; "Hidden Geology", bundle only, is found), and indexes loops in
    ``LogicLoopsDatabaseV11.db``. Logic 11 used the app's patches and the V10 index.
    """
    home = Path.home()
    ama = home / "Music" / "Audio Music Apps"
    lib = "/Library/Application Support/Logic"
    v11 = str(ama / "Databases" / "LogicLoopsDatabaseV11.db")
    bundle = find_library_bundle(v11, lib) if os.path.isfile(v11) else None
    factory_patches = f"{bundle}/Patches" if bundle else f"{resources}/Patches"
    presets = [(f"{resources}/Plug-In Settings", "factory"), (f"{lib}/Plug-In Settings", "factory")]
    if bundle:
        presets.insert(0, (f"{bundle}/Plug-In Settings", "factory"))
    return Sources(
        patch_roots=[(factory_patches, "factory"), (str(ama / "Patches"), "user")],
        filechecks=str(home / "Library/Caches/com.apple.musicapps/Logic/PatchesFileChecksV1000"),
        loops_db=v11 if bundle else str(ama / "Databases" / "LogicLoopsDatabaseV10.db"),
        session_map=f"{resources}/GI/SessionPlayer.glibb/genreCharacterMap.plist",
        pattern_roots=[f"{resources}/Step Sequencer Settings", str(ama / "Step Sequencer Settings")],
        template_roots=[f"{resources}/Project Templates", str(ama / "Project Templates")],
        preset_roots=presets + [(str(ama / "Plug-In Settings"), "user")],
        library_link=bundle or lib,
    )


def library_status(src: Sources | None = None) -> dict:
    """Is the sample library reachable (e.g. the external volume mounted)?"""
    src = src or default_sources()
    link = src.library_link
    target = os.path.realpath(link) if link else None
    return {
        "library_path": link,
        "library_target": target,
        "library_ok": bool(link and os.path.isdir(link)),
        "loops_db_ok": bool(src.loops_db and os.path.isfile(src.loops_db)),
        "patches_ok": any(os.path.isdir(r) for r, _ in src.patch_roots),
    }


# ── helpers ────────────────────────────────────────────────────────────


def _clean(segment: str) -> str:
    """'z01 Kit Pieces' -> 'Kit Pieces', '03 Drums & Percussion' -> 'Drums & Percussion'."""
    return re.sub(r"^(z\d+|\d+)\s+", "", segment).strip()


def _load_plist(path: str):
    # read once, then parse: plistlib.load() on the file object issues thousands of tiny reads
    # per binary plist, which took 120 s for Logic 12's patches on the external drive
    try:
        with open(path, "rb") as f:
            return plistlib.loads(f.read())
    except (OSError, plistlib.InvalidFileException, ValueError):
        return None


def parse_key(text: str) -> tuple[int, str | None]:
    """'G minor' / 'Gm' / 'G min' / 'F# major' / 'Bb' -> (pitch class, 'minor'|'major'|None)."""
    t = text.strip().replace("♯", "#").replace("♭", "b")
    m = re.match(r"^([A-Ga-g])([#b]?)\s*(m|min|minor|maj|major|M)?$", t)
    if not m:
        raise ValueError(f"Bad key {text!r}; use e.g. 'G minor', 'Gm', 'F# major', 'Bb'")
    letter, acc, q = m.groups()
    pc = PITCH_NAMES.index(letter.upper())
    if acc == "#":
        pc = (pc + 1) % 12
    elif acc == "b":
        pc = _FLATS.get((letter + "b").upper(), (pc - 1) % 12)
    scale = None
    if q:
        scale = "major" if q in ("maj", "major", "M") else "minor"
    return pc, scale


def parse_bpm(text: str | int | float) -> tuple[float, float]:
    """'90' -> (85, 95); '80-95' -> (80, 95)."""
    s = str(text).strip()
    if "-" in s:
        lo, hi = (float(x) for x in s.split("-", 1))
    else:
        v = float(s)
        lo, hi = v - 5, v + 5
    if lo <= 0 or hi < lo:
        raise ValueError(f"Bad tempo range {text!r}")
    return lo, hi


def _genres_for_text(*texts: str, tags: list[str] = ()) -> set[str]:
    """Canonical genres whose terms appear in names/categories or whose tags match."""
    blob = " ".join(t.lower() for t in texts if t)
    tagset = {t.lower() for t in tags}
    out = set()
    for g, spec in GENRES.items():
        if any(re.search(r"(?<![a-z])" + re.escape(term) + r"(?![a-z])", blob) for term in spec.get("terms", [])):
            out.add(g)
        if tagset & {t.lower() for t in spec.get("tags", [])}:
            out.add(g)
    return out


def _genres_for_loop_genre(label: str | None) -> set[str]:
    if not label:
        return set()
    return {g for g, spec in GENRES.items() if label in spec.get("loops", [])}


def _genres_for_style(style_name: str) -> set[str]:
    return {g for g, spec in GENRES.items() if style_name in spec.get("styles", [])}


# ── crawl ──────────────────────────────────────────────────────────────


@dataclass
class Item:
    id: str
    type: str
    name: str
    path: str = ""
    category: str = ""
    instrument: str = ""
    genres: set[str] = field(default_factory=set)
    genre_raw: str = ""
    tags: list[str] = field(default_factory=list)
    key_pc: int | None = None
    scale: str | None = None
    tempo: float | None = None
    beats: int | None = None
    time_sig: str | None = None
    loop_kind: str | None = None      # audio | midi | step
    complete: bool | None = None
    owner: str = "factory"
    extra: dict = field(default_factory=dict)


def _flatten_tags(tagging: dict) -> tuple[list[str], list[str]]:
    """MASKTagging -> (all labels worth searching, genre labels)."""
    keep = ("Genres", "Aesthetic", "Positive Emotions", "Negative Emotions", "Sound Descriptors",
            "Instrument Specifics", "Source", "Effects")
    labels, genres = [], []
    for group, entries in (tagging or {}).items():
        if group not in keep or not isinstance(entries, list):
            continue
        for e in entries:
            label = e.get("MASKTagLabel") if isinstance(e, dict) else None
            if label:
                labels.append(label)
                if group == "Genres":
                    genres.append(label)
    return labels, genres


def _kit_pads(channels: list[dict]) -> list[dict]:
    pads = []
    for ch in channels[1:]:
        note = ch.get("Channel_metaPluginNoteNrInput", ch.get("Channel_metaPluginNoteNr"))
        if note is None or not ch.get("Channel_name"):
            continue
        pads.append({"note": int(note), "name": ch["Channel_name"],
                     "category": _clean(ch.get("Channel_chaStrCategory") or "")})
    return sorted(pads, key=lambda p: p["note"])


def classify_patch(folders: list[str]) -> tuple[str, str | None]:
    """(type, kit engine) from a patch's cleaned folder path, for both library layouts.

    Logic 11: ``Instrument/Drum Machine`` (DMD kits; deeper = kit pieces),
    ``Instrument/Drum Kit`` (Drum Kit Designer), ``…/Multi-Channel Kits`` (Producer Kits).
    Logic 12 (``Logic Pro Library.bundle``): ``Instrument/Drums & Percussion/Electronic Drums``
    (DMD kits; ``Kit Pieces`` below), ``…/Acoustic Drums`` (Drum Kit Designer;
    ``Multi-Channel Kits`` below = Producer Kits), ``…/Percussion`` (patches).
    """
    top = folders[0] if folders else ""
    sub = folders[1] if len(folders) > 1 else ""
    if top != "Instrument":
        return "patch", None
    if "Multi-Channel Kits" in folders:
        return "kit", "Producer Kit"
    if sub == "Drum Machine":                                   # 11
        return ("kit", "Drum Machine Designer") if len(folders) == 2 else ("kit_piece", None)
    if sub == "Drum Kit":                                       # 11
        return "kit", "Drum Kit Designer"
    if sub == "Drums & Percussion" and len(folders) > 2:        # 12
        family = folders[2]
        if family == "Electronic Drums":
            return ("kit", "Drum Machine Designer") if len(folders) == 3 else ("kit_piece", None)
        if family == "Acoustic Drums" and len(folders) == 3:
            return "kit", "Drum Kit Designer"
    return "patch", None


LEGACY_LIBRARY = "/Library/Application Support/Logic/"


BUNDLE_CONTENT_DIRS = ("Samples", "Plug-In Settings", "Impulse Responses")


def bundle_sample_index(bundle: str) -> set[tuple[str, str]]:
    """{(folder, file stem)} of every file a patch can need in Logic 12's
    ``Logic Pro Library.bundle``, lower-cased: samples (``Samples``), sampler instruments
    (``Plug-In Settings/Sampler/…``, e.g. Drum Kit Designer's ``.exs`` under ``z_Internal``)
    and impulse responses. One walk (~57,000 samples, 36 s cold on the external drive here)."""
    index: set[tuple[str, str]] = set()
    for sub in BUNDLE_CONTENT_DIRS:
        for dirpath, _dirs, files in os.walk(os.path.join(bundle, sub)):
            folder = os.path.basename(dirpath).lower()
            for f in files:
                if not f.startswith("."):
                    stem = os.path.splitext(f)[0].lower()
                    index.add((folder, stem))
                    index.add(("", stem))  # stem-only key: some folders were renamed
    return index


def sample_present(path: str, index: set[tuple[str, str]] | None) -> bool:
    """Is a patch's FileChecks sample available to the installed Logic?

    Logic 12 keeps the 11.x paths in FileChecks (``/Library/Application Support/Logic/…wav``)
    but loads the converted file from its bundle (``…/Samples/<reorganized>/<same folder>/
    <same stem>.caf``), so with a bundle index those are matched by (folder, stem). A missing
    one makes Logic search the whole library on its main thread (LOGIC.md hazard 13).
    """
    if index is not None and path.startswith(LEGACY_LIBRARY):
        # (folder, stem) first; then the stem alone, because 12 renamed some folders
        # ("Roland TR-606 Processed Kit" -> "Roland TR-606") and turned Studio Horns' .exs into
        # .pst. Measured on 8 random misses: the stem-only key removes every false miss.
        stem = os.path.splitext(os.path.basename(path))[0].lower()
        folder = os.path.basename(os.path.dirname(path)).lower()
        return (folder, stem) in index or ("", stem) in index
    return os.path.exists(path)


def crawl_patches(root: str, owner: str, filechecks: dict,
                  sample_index: set[tuple[str, str]] | None = None) -> list[Item]:
    items: list[Item] = []
    if not os.path.isdir(root):
        return items
    for dirpath, dirnames, _files in os.walk(root):
        bundles = [d for d in dirnames if d.endswith(".patch") and not d.startswith("._")]
        dirnames[:] = [d for d in dirnames if not d.endswith(".patch") and not d.startswith(".")]
        for b in bundles:
            path = os.path.join(dirpath, b)
            rel = os.path.relpath(path, root)
            parts = rel.split(os.sep)
            folders = [_clean(p) for p in parts[:-1]]
            name = b[:-len(".patch")]
            data = _load_plist(os.path.join(path, "data.plist")) or {}
            channels = data.get("channels") or []
            root_ch = next((c for c in channels if c.get("Root")), channels[0] if channels else {})
            display = root_ch.get("Channel_name") or name
            top = folders[0] if folders else ""
            sub = folders[1] if len(folders) > 1 else ""
            # type
            ptype, engine = classify_patch(folders)
            tags_pl = _load_plist(os.path.join(path, "com.apple.musicapps.tags.plist")) or {}
            labels, tag_genres = _flatten_tags(tags_pl.get("MASKTagging") or {})
            meta = _load_plist(os.path.join(path, "com.apple.musicapps.metadata.plist")) or {}
            checks = meta.get("FileChecks") or []
            cached = None if sample_index is not None else filechecks.get(path)
            if cached is not None:
                complete = bool(cached.get("Complete"))
                missing = list(cached.get("MissingFiles") or [])
            else:
                missing = [f for f in checks if isinstance(f, str) and not sample_present(f, sample_index)]
                complete = not missing
            extra: dict = {"engine": engine, "packages": meta.get("PackageNames") or []}
            if missing:
                extra["missing_files"] = missing[:20]
            if ptype == "kit":
                pads = _kit_pads(channels)
                if pads:
                    extra["pads"] = pads
            instrument = sub if top in ("Instrument", "Audio") else top
            item = Item(
                id=f"{ptype}:{os.path.splitext(rel)[0]}" if owner == "factory" else f"{ptype}:user/{os.path.splitext(rel)[0]}",
                type=ptype, name=display, path=path, category="/".join(folders),
                instrument=instrument, tags=labels, genre_raw=", ".join(tag_genres),
                complete=complete, owner=owner, extra=extra)
            item.genres = _genres_for_text(display, "/".join(folders[1:]), tags=labels + tag_genres)
            items.append(item)
    return items


def crawl_session_players(path: str | None) -> tuple[list[Item], dict[str, set[str]]]:
    """Styles, plus {patch relpath (Instrument/...): {genres, style names}} for kit genre tagging."""
    data = _load_plist(path) if path else None
    items, patch_genres = [], {}
    if not data:
        return items, patch_genres
    for group in data.get("Genres", []):
        for ch in group.get("Characters", []):
            ident = ch.get("Identifier") or ch.get("Name")
            style = (ch.get("Name") or "").strip()
            ptype = (ch.get("Type") or "").replace("Type_", "")
            patch = ch.get("DefaultPatchLogic")
            genres = _genres_for_style(style) | _genres_for_text(style, group.get("Name", ""))
            items.append(Item(
                id=f"session_player:{ident}", type="session_player", name=style or ident,
                category=f"{ptype}/{group.get('Name', '')}", instrument=ptype,
                genres=genres, genre_raw=group.get("Name", ""), tempo=ch.get("DefaultTempo"),
                extra={"identifier": ident, "player_type": ptype, "group": group.get("Name"),
                       "default_patch": patch, "default_tempo": ch.get("DefaultTempo")}))
            if patch:
                entry = patch_genres.setdefault(patch, {"genres": set(), "styles": set()})
                entry["genres"] |= genres
                entry["styles"].add(style)
    return items, patch_genres


def crawl_loops(db_path: str | None, check_files: bool = True) -> list[Item]:
    if not db_path or not os.path.isfile(db_path):
        return []
    con = sqlite3.connect(f"file:{urllib.parse.quote(db_path)}?mode=ro&immutable=1", uri=True)
    try:
        packs = dict(con.execute(
            "select r.loopId, p.jamPackName from JamPackLoopRelation r "
            "join JamPacks p on p.identifier = r.jamPackId").fetchall())
        rows = con.execute(
            "select l.id, l.fileURL, l.fileName, l.key, l.keyType, l.tempo, l.numberOfBeats, "
            "l.timeSignatureTop, l.timeSignatureBottom, l.hasMidi, l.fileType, l.lengthInSeconds, "
            "l.hasChords, k.instrumentType, k.instrumentSubType, k.genre, k.descriptors "
            "from Loops l left join LoopsKeywords k on k.loopId = l.id "
            "where coalesce(l.isWebLoop, 0) = 0").fetchall()
    finally:
        con.close()
    items = []
    for (lid, url, fname, key, key_type, tempo, beats, ts_top, ts_bot, has_midi, ftype, length,
         has_chords, inst, subinst, genre, descriptors) in rows:
        path = urllib.parse.unquote(url[len("file://"):]) if url and url.startswith("file://") else (url or "")
        name = os.path.splitext(fname or os.path.basename(path))[0]
        if name.startswith("._"):
            continue
        key_pc = (key - 48) % 12 if key and 48 <= key <= 59 else None
        scale = LOOP_SCALES.get(key_type)
        kind = {0: "audio", 1: "midi", 6: "step"}.get(has_midi, "audio")
        descs = [d for d in (descriptors or "").split(",") if d]
        items.append(Item(
            id=f"loop:{lid}", type="loop", name=name, path=path,
            category=f"{inst or ''}/{subinst or ''}".strip("/"), instrument=inst or "",
            genres=_genres_for_loop_genre(genre), genre_raw=genre or "", tags=descs,
            key_pc=key_pc, scale=scale if key_pc is not None else None,
            tempo=float(tempo) if tempo else None, beats=beats,
            time_sig=f"{ts_top}/{ts_bot}" if ts_top and ts_bot else None, loop_kind=kind,
            complete=(os.path.exists(path) if check_files else None),
            extra={"subinstrument": subinst, "pack": packs.get(lid), "one_shot": ftype == 2,
                   "seconds": round(length, 3) if length else None, "has_chords": bool(has_chords)}))
    return items


def _crawl_files(root: str, suffixes: tuple[str, ...], typ: str, owner: str,
                 dirs_as_items: bool = False) -> list[Item]:
    items: list[Item] = []
    if not os.path.isdir(root):
        return items
    for dirpath, dirnames, files in os.walk(root):
        names = list(files)
        if dirs_as_items:
            hits = [d for d in dirnames if d.lower().endswith(suffixes)]
            dirnames[:] = [d for d in dirnames if not d.lower().endswith(suffixes) and not d.startswith(".")]
            names += hits
        else:
            dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        for f in names:
            if f.startswith(".") or not f.lower().endswith(suffixes):
                continue
            path = os.path.join(dirpath, f)
            rel = os.path.relpath(path, root)
            folders = [_clean(p) for p in rel.split(os.sep)[:-1]]
            name = os.path.splitext(f)[0]
            item = Item(id=f"{typ}:{owner}/{os.path.splitext(rel)[0]}", type=typ, name=name, path=path,
                        category="/".join(folders), instrument=folders[0] if folders else "",
                        owner=owner, complete=True)
            item.genres = _genres_for_text(name, "/".join(folders))
            items.append(item)
    return items


def crawl(src: Sources, check_loop_files: bool = True) -> list[Item]:
    filechecks = _load_plist(src.filechecks) if src.filechecks and os.path.isfile(src.filechecks) else {}
    items: list[Item] = []
    bundle = (src.library_link if src.library_link and src.library_link.endswith(LIBRARY_BUNDLE_NAME)
              and os.path.isdir(src.library_link) else None)
    index = bundle_sample_index(bundle) if bundle else None
    for root, owner in src.patch_roots:
        items += crawl_patches(root, owner, filechecks or {}, index)
    players, patch_genres = crawl_session_players(src.session_map)
    by_rel, by_name = {}, {}
    factory_root = next(r for r, o in src.patch_roots if o == "factory")
    for it in items:
        if it.owner == "factory" and it.type in ("kit", "patch"):
            rel = os.path.relpath(it.path, factory_root)
            by_rel[rel] = it
            if it.type == "kit" or it.name not in by_name:  # a kit wins a name clash
                by_name[it.name] = (rel, it)

    def resolve(rel: str):
        """The library item for a Session Player map path. The map (in the app) still names
        11.x paths ("Instrument/Drum Machine/Dusty Fingers.patch"); Logic 12's bundle has the
        same patch elsewhere, so fall back to the patch name."""
        if rel in by_rel:
            return rel, by_rel[rel]
        return by_name.get(os.path.splitext(os.path.basename(rel))[0], (None, None))

    for rel, info in patch_genres.items():
        _, it = resolve(rel)
        if it:
            it.genres |= info["genres"]
            it.extra["session_player_styles"] = sorted(info["styles"])
    for sp in players:
        mapped = sp.extra.get("default_patch")
        if mapped:
            cur, _ = resolve(mapped)
            if cur != mapped:
                sp.extra["default_patch_mapped"] = mapped   # as written in the app's map
                sp.extra["default_patch"] = cur              # in the installed library, or None
    items += players
    items += crawl_loops(src.loops_db, check_files=check_loop_files)
    for root in src.pattern_roots:
        items += _crawl_files(root, (".pattern",), "pattern", "factory" if "Contents/Resources" in root else "user")
    for root in src.template_roots:
        items += _crawl_files(root, (".logicx", ".logic"), "template",
                              "factory" if "Contents/Resources" in root else "user", dirs_as_items=True)
    for root, owner in src.preset_roots:
        items += _crawl_files(root, (".pst", ".acp", ".cst"), "preset", owner)
    # de-duplicate ids (same file reachable twice)
    seen, unique = set(), []
    for it in items:
        if it.id not in seen:
            seen.add(it.id)
            unique.append(it)
    return unique


# ── catalogue DB ───────────────────────────────────────────────────────

_SCHEMA = """
create table meta (k text primary key, v text);
create table items (
  rowid integer primary key, id text unique, type text, name text, path text, category text,
  instrument text, genres text, genre_raw text, tags text, key_pc integer, scale text,
  tempo real, beats integer, time_sig text, loop_kind text, complete integer, owner text, extra text);
create index items_type on items(type);
create virtual table items_fts using fts5(name, category, instrument, genres, genre_raw, tags,
  content='items', content_rowid='rowid', tokenize='unicode61 remove_diacritics 2');
"""


def default_catalog_path() -> Path:
    """``$CLI_ANYTHING_LOGIC_PRO_CATALOG`` if set, else ``<harness home>/catalog.db``.

    A build reads ~6,000 patch bundles; with Logic 12's library on a USB ExFAT drive that takes
    about 2.5 minutes (11.x, app-internal patches: ~13 s), so separate homes (e.g. the E2E
    tests) can share one catalogue through the variable.
    """
    env = os.environ.get("CLI_ANYTHING_LOGIC_PRO_CATALOG")
    if env:
        return Path(env).expanduser()
    from cli_anything.logic_pro.core.session import harness_home
    return harness_home() / "catalog.db"


def build(src: Sources | None = None, db_path: str | os.PathLike | None = None,
          check_loop_files: bool = True) -> dict:
    """Crawl the library and (re)write the catalogue atomically."""
    src = src or default_sources()
    db_path = Path(db_path or default_catalog_path())
    db_path.parent.mkdir(parents=True, exist_ok=True)
    started = time.time()
    items = crawl(src, check_loop_files=check_loop_files)
    fd, tmp = tempfile.mkstemp(suffix=".db", dir=db_path.parent)
    os.close(fd)
    try:
        con = sqlite3.connect(tmp)
        con.executescript(_SCHEMA)
        con.executemany(
            "insert into items (id,type,name,path,category,instrument,genres,genre_raw,tags,key_pc,scale,"
            "tempo,beats,time_sig,loop_kind,complete,owner,extra) values (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            [(i.id, i.type, i.name, i.path, i.category, i.instrument, ",".join(sorted(i.genres)),
              i.genre_raw, ",".join(i.tags), i.key_pc, i.scale, i.tempo, i.beats, i.time_sig, i.loop_kind,
              None if i.complete is None else int(i.complete), i.owner, json.dumps(i.extra))
             for i in items])
        con.execute("insert into items_fts(items_fts) values('rebuild')")
        counts = dict(con.execute("select type, count(*) from items group by type").fetchall())
        incomplete = dict(con.execute(
            "select type, count(*) from items where complete = 0 group by type").fetchall())
        meta = {"built_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "fingerprint": src.fingerprint(),
                "counts": counts, "incomplete": incomplete, "seconds": round(time.time() - started, 1)}
        con.executemany("insert into meta values (?, ?)", [(k, json.dumps(v)) for k, v in meta.items()])
        con.commit()
        con.close()
        os.replace(tmp, db_path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return {"catalog": str(db_path), **meta}


def _open(db_path: str | os.PathLike | None = None, src: Sources | None = None,
          auto_build: bool = True) -> sqlite3.Connection:
    db_path = Path(db_path or default_catalog_path())
    src = src or default_sources()
    stale = not db_path.exists()
    if not stale:
        try:
            con = sqlite3.connect(db_path)
            fp = json.loads(con.execute("select v from meta where k='fingerprint'").fetchone()[0])
            con.close()
            stale = fp != src.fingerprint()
        except (sqlite3.Error, TypeError, ValueError):
            stale = True
    if stale:
        if not auto_build:
            raise FileNotFoundError(f"No up-to-date catalogue at {db_path}; run: sounds index")
        build(src, db_path)
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    return con


def kit_pads(name: str, db_path: str | os.PathLike | None = None) -> dict[int, str] | None:
    """A Drum Machine Designer kit's pad map {note: pad name} from the catalogue, or None (no
    catalogue, no such kit, or a kit without a pad map). Never builds the catalogue."""
    path = Path(db_path or default_catalog_path())
    if not path.exists():
        return None
    try:
        con = sqlite3.connect(path)
        rows = con.execute("select extra from items where type = 'kit' and name = ?", (name,)).fetchall()
        con.close()
    except sqlite3.Error:
        return None
    for (extra,) in rows:
        pads = (json.loads(extra or "{}") or {}).get("pads") or []
        if pads:
            return {int(p["note"]): p["name"] for p in pads if p.get("name")}
    return None


def stats(db_path=None, src=None) -> dict:
    con = _open(db_path, src)
    meta = {r["k"]: json.loads(r["v"]) for r in con.execute("select k, v from meta")}
    genres: dict[str, dict[str, int]] = {}
    for row in con.execute("select type, genres from items where genres != ''"):
        for g in row["genres"].split(","):
            genres.setdefault(g, {}).setdefault(row["type"], 0)
            genres[g][row["type"]] += 1
    con.close()
    return {**meta, "by_genre": dict(sorted(genres.items()))}


def _row_to_dict(row: sqlite3.Row, full: bool = False) -> dict:
    d = {
        "id": row["id"], "type": row["type"], "name": row["name"], "category": row["category"],
        "instrument": row["instrument"] or None,
        "genres": [g for g in (row["genres"] or "").split(",") if g],
        "complete": None if row["complete"] is None else bool(row["complete"]),
        "path": row["path"],
    }
    if row["type"] == "loop":
        d.update(key=(f"{PITCH_NAMES[row['key_pc']]} {row['scale'] or ''}".strip()
                      if row["key_pc"] is not None else None),
                 tempo=row["tempo"], beats=row["beats"], loop_kind=row["loop_kind"],
                 genre=row["genre_raw"] or None, descriptors=[t for t in (row["tags"] or "").split(",") if t])
    if row["type"] == "session_player":
        d["tempo"] = row["tempo"]
    extra = json.loads(row["extra"] or "{}")
    if row["type"] == "session_player":
        d["default_patch"] = extra.get("default_patch")
    if full:
        d["tags"] = [t for t in (row["tags"] or "").split(",") if t]
        d["genre_raw"] = row["genre_raw"] or None
        d["time_sig"] = row["time_sig"]
        d["owner"] = row["owner"]
        d["extra"] = extra
    elif row["type"] == "kit":
        d["engine"] = extra.get("engine")
        if extra.get("session_player_styles"):
            d["session_player_styles"] = extra["session_player_styles"]
    return d


def _fts_query(text: str) -> str:
    tokens = re.findall(r"[\w&#]+", text.lower())
    return " AND ".join(f'"{t}"*' for t in tokens)


def search(query: str = "", types: list[str] | None = None, genre: str | None = None,
           instrument: str | None = None, key: str | None = None, bpm: str | None = None,
           loop_kind: str | None = None, include_incomplete: bool = False, include_one_shots: bool = False,
           limit: int = 20, db_path=None, src=None) -> dict:
    """Search the catalogue. ``query`` is full-text over name, category, instrument,
    genres and tags; the other arguments are filters (all optional)."""
    types = [t for t in (types or []) if t]
    for t in types:
        if t not in ITEM_TYPES:
            raise ValueError(f"Unknown type {t!r}; use one of {ITEM_TYPES}")
    where, args = [], []
    if types:
        where.append(f"i.type in ({','.join('?' * len(types))})")
        args += types
    elif not query:
        where.append("i.type not in ('kit_piece', 'preset')")  # browsing: lead with playable things
    g = canonical_genre(genre) if genre else None
    if g:
        parent = GENRES[g].get("parent")
        if parent:
            where.append("((',' || i.genres || ',') like ? or "
                         "(i.type = 'loop' and (',' || i.genres || ',') like ?))")
            args += [f"%,{g},%", f"%,{parent},%"]
        else:
            where.append("(',' || i.genres || ',') like ?")
            args.append(f"%,{g},%")
    if instrument:
        where.append("(lower(i.instrument) like ? or lower(i.category) like ?)")
        args += [f"%{instrument.lower()}%"] * 2
    key_pc = scale = None
    if key:
        key_pc, scale = parse_key(key)
        where.append("i.key_pc = ?")
        args.append(key_pc)
        if scale:
            where.append("(i.scale = ? or i.scale in ('both', 'neither'))")
            args.append(scale)
    if bpm is not None:
        lo, hi = parse_bpm(bpm)
        where.append("i.tempo between ? and ?")
        args += [lo, hi]
    if loop_kind:
        if loop_kind not in ("audio", "midi", "step"):
            raise ValueError("loop_kind must be audio, midi or step")
        where.append("i.loop_kind = ?")
        args.append(loop_kind)
    if not include_incomplete:
        where.append("coalesce(i.complete, 1) = 1")
    if not include_one_shots:
        where.append("coalesce(json_extract(i.extra, '$.one_shot'), 0) = 0")
    order_types = "case i.type " + " ".join(f"when '{t}' then {n}" for n, t in enumerate(ITEM_TYPES)) + " end"
    con = _open(db_path, src)
    try:
        if query.strip():
            sql = ("select i.*, bm25(items_fts, 10.0, 3.0, 2.0, 4.0, 2.0, 1.0) as score from items_fts "
                   "join items i on i.rowid = items_fts.rowid where items_fts match ?"
                   + (" and " + " and ".join(where) if where else "")
                   + f" order by (lower(i.name) = lower(?)) desc, score, {order_types}, i.name limit ?")
            rows = con.execute(sql, [_fts_query(query), *args, query.strip(), limit]).fetchall()
        else:
            sql = ("select i.* from items i" + (" where " + " and ".join(where) if where else "")
                   + f" order by {order_types}, i.name limit ?")
            rows = con.execute(sql, [*args, limit]).fetchall()
        total_sql = ("select count(*) from items_fts join items i on i.rowid = items_fts.rowid "
                     "where items_fts match ?" + (" and " + " and ".join(where) if where else "")
                     if query.strip() else
                     "select count(*) from items i" + (" where " + " and ".join(where) if where else ""))
        total = con.execute(total_sql, ([_fts_query(query)] if query.strip() else []) + args).fetchone()[0]
    finally:
        con.close()
    return {"query": query, "filters": {"types": types or None, "genre": g, "instrument": instrument,
                                        "key": key, "bpm": bpm, "loop_kind": loop_kind,
                                        "include_incomplete": include_incomplete},
            "total": total, "results": [_row_to_dict(r) for r in rows]}


def info(item_id: str, db_path=None, src=None) -> dict:
    con = _open(db_path, src)
    try:
        row = con.execute("select * from items where id = ?", (item_id,)).fetchone()
        if row is None:  # allow exact name lookup too
            rows = con.execute("select * from items where lower(name) = lower(?) "
                               f"order by case type when 'kit' then 0 when 'patch' then 1 else 2 end",
                               (item_id,)).fetchall()
            if not rows:
                raise LookupError(f"No catalogue item {item_id!r}; try: sounds search {item_id!r}")
            if len(rows) > 1:
                return {"ambiguous": True, "matches": [_row_to_dict(r) for r in rows[:20]]}
            row = rows[0]
        return _row_to_dict(row, full=True)
    finally:
        con.close()
