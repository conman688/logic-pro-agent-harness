"""Project lifecycle through Logic Pro's AppleScript Standard Suite.

These operations need only the Automation permission (no Accessibility):

* ``new``   -- write a seed SMF (tempo + meter), ``open`` it (Logic builds a new
               project from it), ``save ... in`` the target path, then close the
               untitled copy and reopen the saved bundle so the live document
               points at the real path. (Logic's ``save in`` behaves like
               "save a copy": the live document keeps its untitled path.)
* ``open``  -- ``open POSIX file`` for .logicx / .logic / .band / .mid.
* ``save``  -- ``save document N`` (or save-as via the same copy+reopen dance).
* ``close`` -- ``close document N saving yes|no``.
* ``info``  -- read-only parse of the bundle's ``Alternatives/NNN/MetaData.plist``
               and ``Resources/ProjectInformation.plist``. Bundle internals are
               never written.
"""

from __future__ import annotations

import os
import plistlib
import shutil
import tempfile
import time
from pathlib import Path

from cli_anything.logic_pro.core import midi as midi_mod
from cli_anything.logic_pro.core.session import Session
from cli_anything.logic_pro.utils import macos_bridge as bridge

OPENABLE_EXTENSIONS = (".logicx", ".logic", ".band", ".mid", ".midi")


def _real(path: str | os.PathLike) -> str:
    return os.path.realpath(os.path.abspath(os.path.expanduser(str(path))))


# ── live documents ─────────────────────────────────────────────────────


def list_documents() -> list[dict]:
    """Open Logic documents (never launches Logic)."""
    if not bridge.is_logic_running():
        return []
    script = (
        'set out to ""\n'
        f"tell {bridge.LOGIC_APP}\n"
        "  repeat with d in documents\n"
        '    set p to ""\n'
        "    try\n"
        "      set p to (path of d) as text\n"
        "    end try\n"
        "    set out to out & (name of d) & tab & p & tab & ((modified of d) as text) & linefeed\n"
        "  end repeat\n"
        "end tell\n"
        "return out"
    )
    docs = []
    for i, line in enumerate(l for l in bridge.run_applescript(script).split("\n") if l.strip()):
        name, path, modified = (line.split("\t") + ["", ""])[:3]
        docs.append({"index": i + 1, "name": name, "path": path or None,
                     "modified": modified == "true"})
    return docs


def find_document(path: str | None) -> dict | None:
    docs = list_documents()
    if path:
        target = _real(path)
        for d in docs:
            if d["path"] and _real(d["path"]) == target:
                return d
        return None
    return docs[0] if docs else None


def _require_document(session: Session) -> dict:
    doc = find_document(session.state.get("project_path"))
    if doc is None:
        doc = find_document(None)
    if doc is None:
        raise RuntimeError("No Logic Pro document is open. Run: project open PATH  or  project new PATH")
    return doc


LAST_LAUNCH: dict = {}


def _open_in_logic(path: str) -> None:
    """Open ``path`` in Logic, launching it first (and clearing launch popups) if needed."""
    if not bridge.is_logic_running():
        LAST_LAUNCH.clear()
        LAST_LAUNCH.update(bridge.launch_logic())
    bridge.run_applescript(f"tell {bridge.LOGIC_APP} to open (POSIX file {bridge.as_quote(path)})",
                           timeout=180)


def _wait_new_document(before: set[str], timeout: float) -> dict:
    def probe():
        for d in list_documents():
            key = _real(d["path"]) if d["path"] else d["name"]
            if key not in before:
                return d
        return None
    return bridge.wait_until(probe, timeout, what="Logic to open a new document "
                             "(check Logic for a modal dialog)")


def _doc_keys() -> set[str]:
    return {(_real(d["path"]) if d["path"] else d["name"]) for d in list_documents()}


def _wait_document_at(path: str, timeout: float) -> dict:
    doc = bridge.wait_until(lambda: find_document(path), timeout,
                            what=f"Logic to open {path}")
    bridge.wait_tracks_window()
    return doc


# Logic can crash (use-after-free in the audio I/O thread, seen with MIDI FX
# patches) if a project is opened while the previous one is still tearing down.
CLOSE_SETTLE = 2.0


def _close_document(doc: dict, save: bool = False, timeout: float = 120.0) -> None:
    """Close ``doc`` and wait until Logic has really released it, then settle."""
    key = _real(doc["path"]) if doc.get("path") else doc["name"]
    panel = bridge.open_dialog()
    if panel:       # a close under an open panel risks a crash (hazards 14-15, X1 C6)
        raise RuntimeError(f"Logic has a panel or dialog open ({panel!r}); {doc['name']} was not "
                           "closed. Dismiss it in Logic, then retry.")
    bridge.run_applescript(
        f"tell {bridge.LOGIC_APP} to close document {doc['index']} saving {'yes' if save else 'no'}",
        timeout=timeout)
    bridge.wait_until(lambda: key not in _doc_keys(), 30, what=f"Logic to close {doc['name']}")
    time.sleep(CLOSE_SETTLE)
    remove_empty_shell(doc.get("path"))


def remove_empty_shell(path: str | None) -> bool:
    """Delete a ``.logicx`` folder that holds no files at all.

    Logic creates ``~/Music/Logic/Untitled N.logicx`` (only an empty
    ``Alternatives/…/Undo Data.nosync`` tree) for every unsaved new project, e.g.
    after ``midi import --new-project``, and leaves it behind when the project is
    closed without saving. A real project always contains files, so it is never touched.
    """
    if not path or not path.endswith(".logicx") or not os.path.isdir(path):
        return False
    for _root, _dirs, files in os.walk(path):
        if files:
            return False
    shutil.rmtree(path)
    return True


def _close_open_documents() -> list[str]:
    """Close every open document before opening another project.

    With a saved project open, Logic answers ``open`` with a modal "Do you want to
    close the current project before opening a new project?" (Close / Don't Close /
    Cancel), which blocks the AppleEvent until it times out. Closing first avoids
    it. Unsaved work is never discarded: a modified document raises instead.
    """
    docs = list_documents()
    dirty = [d["name"] for d in docs if d["modified"]]
    if dirty:
        raise RuntimeError(
            f"Logic has unsaved changes in {dirty}. Run `project save` (or "
            "`project close --save` / `project close --no-save`) before opening another project.")
    closed = []
    for doc in reversed(docs):  # highest index first keeps the others' indexes valid
        _close_document(doc)
        closed.append(doc["name"])
    return closed


def _save_copy_and_reopen(doc: dict, dest: str, timeout: float) -> dict:
    bridge.run_applescript(
        f"tell {bridge.LOGIC_APP} to save document {doc['index']} in (POSIX file {bridge.as_quote(dest)})",
        timeout=timeout)
    bridge.wait_until(lambda: metadata_plist(dest), timeout, what=f"{dest} to be written")
    _close_document(doc)
    _open_in_logic(dest)
    return _wait_document_at(dest, timeout)


# ── bundle metadata (read-only) ────────────────────────────────────────


def metadata_plist(bundle: str | os.PathLike) -> Path | None:
    alts = Path(bundle) / "Alternatives"
    if not alts.is_dir():
        return None
    candidates = sorted((p for p in alts.iterdir() if (p / "MetaData.plist").is_file()),
                        key=lambda p: (not p.name.isdigit(), int(p.name) if p.name.isdigit() else 0))
    return candidates[0] / "MetaData.plist" if candidates else None


def read_project_metadata(bundle: str | os.PathLike) -> dict:
    bundle = Path(_real(bundle))
    if not bundle.is_dir():
        raise FileNotFoundError(f"Not a Logic project bundle: {bundle}")
    meta_path = metadata_plist(bundle)
    if meta_path is None:
        raise FileNotFoundError(f"{bundle} has no Alternatives/*/MetaData.plist (never saved?)")
    with open(meta_path, "rb") as f:
        meta = plistlib.load(f)
    info: dict = {}
    info_path = bundle / "Resources" / "ProjectInformation.plist"
    if info_path.is_file():
        with open(info_path, "rb") as f:
            info = plistlib.load(f)
    num = meta.get("SongSignatureNumerator")
    den = meta.get("SongSignatureDenominator")
    key = meta.get("SongKey")
    return {
        "bundle": str(bundle),
        "alternative": meta_path.parent.name,
        "tempo_bpm": meta.get("BeatsPerMinute"),
        "time_signature": f"{num}/{den}" if num and den else None,
        "sample_rate": meta.get("SampleRate"),
        "key": f"{key} {meta.get('SongGenderKey', '')}".strip() if key else None,
        "num_tracks": meta.get("NumberOfTracks"),
        "audio_files": list(meta.get("AudioFiles", [])),
        "unused_audio_files": list(meta.get("UnusedAudioFiles", [])),
        "has_ara_plugins": bool(meta.get("HasARAPlugins")),
        "last_saved_from": info.get("LastSavedFrom"),
        "metadata_mtime": meta_path.stat().st_mtime,
    }


# ── commands ───────────────────────────────────────────────────────────


def _normalize_bundle_path(path: str) -> str:
    path = _real(path)
    if not path.endswith(".logicx"):
        path += ".logicx"
    return path


def _sync_session_from_metadata(session: Session, label: str, bundle: str, **extra) -> dict:
    meta = read_project_metadata(bundle)
    session.update(
        label,
        project_path=bundle,
        project_name=Path(bundle).stem,
        tempo_bpm=meta["tempo_bpm"] or session.state["tempo_bpm"],
        time_signature=meta["time_signature"] or session.state["time_signature"],
        dirty=False,
        **extra,
    )
    return meta


def new_project(session: Session, path: str, tempo_bpm: float = 120.0,
                time_signature: str = "4/4", timeout: float = 120.0) -> dict:
    dest = _normalize_bundle_path(path)
    if os.path.exists(dest):
        raise FileExistsError(f"{dest} already exists; choose a new path or use: project open")
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    bridge.find_logic()
    with tempfile.TemporaryDirectory(prefix="cli-anything-logic-") as tmp:
        seed = os.path.join(tmp, f"{Path(dest).stem}.mid")
        midi_mod.write_seed_midi(seed, tempo_bpm, time_signature, Path(dest).stem)
        closed = _close_open_documents()
        before = _doc_keys()
        _open_in_logic(seed)
        doc = _wait_new_document(before, timeout)
        doc = _save_copy_and_reopen(doc, dest, timeout)
    meta = _sync_session_from_metadata(
        session, f"project new {Path(dest).name}", dest,
        tracks=[], selected_track=None, transport="stopped", position="1 1 1 1")
    warnings = []
    if meta["tempo_bpm"] is None or abs(float(meta["tempo_bpm"]) - float(tempo_bpm)) > 0.01:
        warnings.append(f"Logic saved tempo {meta['tempo_bpm']}, requested {tempo_bpm}")
    if meta["time_signature"] != time_signature:
        warnings.append(f"Logic saved meter {meta['time_signature']}, requested {time_signature}")
    return {"action": "new", "project": dest, "document": doc, "metadata": meta,
            "launch": dict(LAST_LAUNCH) or None,
            "closed_first": closed,
            "verified": not warnings, "warnings": warnings}


def open_project(session: Session, path: str, timeout: float = 120.0) -> dict:
    src = _real(path)
    if not os.path.exists(src):
        raise FileNotFoundError(f"No such file: {src}")
    if not src.lower().endswith(OPENABLE_EXTENSIONS):
        raise ValueError(f"Unsupported file type; expected one of {OPENABLE_EXTENSIONS}")
    bridge.find_logic()
    is_bundle = src.lower().endswith((".logicx", ".logic", ".band"))
    already = find_document(src) if is_bundle else None
    if already:
        doc = already
    elif is_bundle:
        closed = _close_open_documents()
        _open_in_logic(src)
        doc = _wait_document_at(src, timeout)
    else:
        closed = _close_open_documents()
        before = _doc_keys()
        _open_in_logic(src)
        doc = _wait_new_document(before, timeout)
    if is_bundle and metadata_plist(src):
        meta = _sync_session_from_metadata(session, f"project open {Path(src).name}", src,
                                           tracks=[], selected_track=None)
    else:
        info = midi_mod.inspect_midi(src) if src.lower().endswith((".mid", ".midi")) else {}
        meta = None
        session.update(f"project open {Path(src).name}",
                       project_path=doc["path"], project_name=doc["name"],
                       tempo_bpm=info.get("tempo_bpm", session.state["tempo_bpm"]),
                       time_signature=info.get("time_signature", session.state["time_signature"]),
                       tracks=[], selected_track=None, dirty=True)
    return {"action": "open", "source": src, "already_open": bool(already),
            "launch": dict(LAST_LAUNCH) or None,
            "closed_first": [] if already else closed, "document": doc, "metadata": meta}


def save_project(session: Session, output: str | None = None, timeout: float = 120.0) -> dict:
    doc = _require_document(session)
    if output:
        dest = _normalize_bundle_path(output)
        if os.path.exists(dest) and (not doc["path"] or _real(doc["path"]) != dest):
            raise FileExistsError(f"{dest} already exists; refusing to overwrite another project")
        if doc["path"] and _real(doc["path"]) == dest:
            output = None
        else:
            doc = _save_copy_and_reopen(doc, dest, timeout)
    if not output:
        dest = doc["path"]
        if not dest or not metadata_plist(dest):
            raise RuntimeError(
                "This document has never been saved; pass an output path: project save PATH.logicx")
        before = metadata_plist(dest).stat().st_mtime
        bridge.run_applescript(f"tell {bridge.LOGIC_APP} to save document {doc['index']}",
                               timeout=timeout)
        if doc["modified"]:
            bridge.wait_until(lambda: metadata_plist(dest).stat().st_mtime > before, timeout,
                              what="Logic to write the project")
    # Save-as reopens the copy: loops placed in the old document now live in the copy.
    old = session.state.get("project_path")
    loops = [{**l, "project": _real(dest)} if l.get("project") == old else l
             for l in session.state.get("loops", [])]
    meta = _sync_session_from_metadata(session, f"project save {Path(dest).name}", _real(dest),
                                       loops=loops)
    return {"action": "save", "project": _real(dest), "document": find_document(dest),
            "metadata": meta}


def close_project(session: Session, save: bool = False, discard: bool = False,
                  path: str | None = None) -> dict:
    """Close one document, never a guess (X1 C1): ``path`` (a scratch project) or the session's
    project must be open, or with neither exactly one document. A modified document closes only
    with ``save`` or ``discard``."""
    docs = list_documents()
    want = path or session.state.get("project_path")
    if want:
        doc = next((d for d in docs if d["path"] and _real(d["path"]) == _real(want)), None)
        if doc is None:
            raise RuntimeError(f"{want} is not open (no longer open in Logic); nothing closed. "
                               "Run `project list` to see what is open.")
    elif len(docs) == 1:
        doc = docs[0]
    elif not docs:
        raise RuntimeError("No Logic Pro document is open.")
    else:
        raise RuntimeError(f"{len(docs)} documents are open and the session names none; say "
                           "which with `project open PATH` first. Nothing closed.")
    if doc["modified"] and not (save or discard):
        raise RuntimeError(f"{doc['name']} has unsaved changes. Run `project close --save` or "
                           "`project close --discard`. Nothing closed.")
    _close_document(doc, save=save)
    session.update("project close", project_path=None, project_name=None, tracks=[],
                   selected_track=None, transport="stopped", dirty=False)
    return {"action": "close", "document": doc, "saved": save}


# ── hazard 16: stale File-menu items (LOGIC.md) ─────────────────────────

STALE_PROBE = ("File", "Bounce", "Project or Section…")   # enabled whenever a document is open


def menus_stale() -> bool:
    """A document is open but File > Bounce > Project or Section… reads disabled: Logic's
    File-menu submenu items are stale (hazard 16) and stay so until Logic is relaunched."""
    return bool(list_documents()) and not bridge.menu_item_enabled(*STALE_PROBE)


def relaunch_logic(session: Session, path: str, timeout: float = 240.0) -> dict:
    """Quit Logic (the document at ``path`` is saved), start it again and reopen ``path``."""
    import time
    bridge.run_applescript(f"tell {bridge.LOGIC_APP} to quit", timeout=120)
    deadline = time.monotonic() + 120
    while bridge.is_logic_running():
        if time.monotonic() > deadline:
            raise TimeoutError("Logic did not quit within 120 s (a dialog may be asking something).")
        time.sleep(0.5)
    time.sleep(2.0)                      # settle before a new instance (hazards 1-2)
    launched = bridge.launch_logic(timeout=timeout)
    opened = open_project(session, path)
    return {"launch": launched, "reopened": opened["document"]}


def _relaunch_for_stale(session: Session, label: str) -> str:
    """Relaunch Logic and reopen its one saved document; never throws work away: unsaved changes,
    an untitled document or several documents raise StaleMenusError instead."""
    docs = list_documents()
    doc = docs[0] if len(docs) == 1 else None
    if doc is None or doc["modified"] or not doc["path"]:
        raise bridge.StaleMenusError(
            f"{label} reads disabled because Logic's File menu is stale (LOGIC.md hazard 16: a key "
            "reached Logic while no document was open). The harness relaunches Logic to fix it only "
            "when one saved document is open; here there are unsaved changes or other documents "
            f"({[(d['name'], d['modified']) for d in docs]}). Save, quit and relaunch Logic, then retry.")
    r = relaunch_logic(session, doc["path"])
    return f"relaunched Logic and reopened {r['reopened']['name']} (stale File menu, LOGIC.md hazard 16)"


def _label(menu: str, item: str, sub: str | None) -> str:
    return " > ".join(p for p in (menu, item, sub) if p)


def recover_stale_menus(session: Session, menu: str, item: str, sub: str | None = None) -> str | None:
    """Before pressing ``menu > item > sub``: if it reads disabled because the File menu is stale,
    relaunch Logic and reopen the document (saved only). Returns what was done, or None."""
    if bridge.menu_item_enabled(menu, item, sub) or not menus_stale():
        return None
    return _relaunch_for_stale(session, _label(menu, item, sub))


def trigger_menu_recovering(session: Session, menu: str, item: str, sub: str | None = None) -> str:
    """``bridge.trigger_menu``; when the item reads disabled because the File menu is stale,
    relaunch Logic (one saved document only) and press it once more. Returns "menu" or what was
    done; an item still disabled after the relaunch raises MenuItemDisabledError."""
    try:
        bridge.trigger_menu(menu, item, sub)
        return "menu"
    except bridge.MenuItemDisabledError:
        if not menus_stale():
            raise
        how = _relaunch_for_stale(session, _label(menu, item, sub))
    bridge.trigger_menu(menu, item, sub)
    return how


def project_info(session: Session, path: str | None = None) -> dict:
    target = path or session.state.get("project_path")
    result: dict = {"project_path": _real(target) if target else None, "metadata": None,
                    "live": {"logic_running": bridge.is_logic_running(), "document": None}}
    if target and os.path.isdir(_real(target)) and metadata_plist(_real(target)):
        result["metadata"] = read_project_metadata(target)
    if result["live"]["logic_running"]:
        result["live"]["documents"] = list_documents()
        if target:
            result["live"]["document"] = find_document(target)
    result["session"] = session.to_dict()
    return result


# ── 2.1 project readback: regions ──────────────────────────────────────

TICKS_PER_QUARTER = 960      # Logic's resolution
DIVISION_QUARTERS = 0.25     # Logic's default display division /16


def position_beats(words: dict, time_signature: str = "4/4", absolute: bool = True) -> float:
    """Logic's position words ({'bar', 'beat', 'division', 'tick'}) -> quarter-note beats.

    A bar is numerator x (4 / denominator) quarters and a beat is one denominator note
    (an eighth in 6/8); a division is a 1/16 (Logic's default) and a tick 1/960 quarter.
    ``absolute`` positions count from bar 1 beat 1 (missing units are 1, ticks 0); lengths
    count units (missing units are 0)."""
    num, den = (int(x) for x in time_signature.split("/"))
    beat_q = 4 / den
    bar_q = num * beat_q
    if absolute:
        return ((words.get("bar", 1) - 1) * bar_q + (words.get("beat", 1) - 1) * beat_q
                + (words.get("division", 1) - 1) * DIVISION_QUARTERS
                + (words.get("tick", 1) - 1) / TICKS_PER_QUARTER)
    return (words.get("bar", 0) * bar_q + words.get("beat", 0) * beat_q
            + words.get("division", 0) * DIVISION_QUARTERS + words.get("tick", 0) / TICKS_PER_QUARTER)


def project_regions(session: Session) -> dict:
    """Every region per track, read from Logic's Tracks area (Accessibility), with positions
    converted to quarter-note beats using the project meter (from the last save)."""
    from cli_anything.logic_pro.utils.macos_bridge import parse_position_words
    doc = _require_document(session)
    meter = "4/4"
    if doc.get("path") and metadata_plist(doc["path"]):
        meter = read_project_metadata(doc["path"]).get("time_signature") or meter
    tracks = bridge.logic_regions()
    count = 0
    for lane in tracks:
        for r in lane["regions"]:
            count += 1
            for field, text in (("start_beats", r.get("start")), ("end_beats", r.get("end"))):
                if text:
                    r[field] = round(position_beats(parse_position_words(text), meter, True), 4)
            # Logic's Length text counts 4/4 bars and quarter beats whatever the meter (measured
            # in 6/8: a 2-bar region reads "1 bar 2 beats"), so the length comes from the positions
            if "start_beats" in r and "end_beats" in r:
                r["length_beats"] = round(r["end_beats"] - r["start_beats"], 4)
            elif r.get("length"):
                r["length_beats"] = round(position_beats(parse_position_words(r["length"]), "4/4", False), 4)
    return {"document": doc, "time_signature": meter, "tracks": tracks, "regions": count,
            "note": "positions assume Logic's default /16 division; regions are read from the Tracks area"}


# ── D4: explain / diff (offline ProjectData decoder, live snapshot) ────


def _snapshot_explain(doc: dict, timeout: float, with_notes: bool) -> dict:
    """Explain an open document as it is now: unsaved or untitled documents are saved as a
    copy to a temp folder (``save document N in``: the live document keeps its path and its
    modified state), which is read and then removed."""
    from cli_anything.logic_pro.core import projectdata
    if doc.get("path") and not doc["modified"] and metadata_plist(doc["path"]):
        result = projectdata.explain(doc["path"], with_notes=with_notes)
        result["source_state"] = "saved (no unsaved changes)"
        return result
    with tempfile.TemporaryDirectory(prefix="cli-anything-logic-explain-") as tmp:
        dest = os.path.join(tmp, "snapshot.logicx")
        bridge.run_applescript(
            f"tell {bridge.LOGIC_APP} to save document {doc['index']} in "
            f"(POSIX file {bridge.as_quote(dest)})", timeout=timeout)
        bridge.wait_until(lambda: metadata_plist(dest), timeout, what="the snapshot to be written")
        result = projectdata.explain(dest, with_notes=with_notes)
    result["project"] = doc.get("path") or doc["name"]
    result["source_state"] = ("snapshot of the open document (unsaved changes included; the "
                              "document was not saved)")
    return result


def explain_project(session: Session, path: str | None = None, alternative: str | None = None,
                    with_notes: bool = False, timeout: float = 120.0) -> dict:
    """``path``: read that saved bundle offline (Logic not needed). No path: the open
    document, including unsaved changes."""
    from cli_anything.logic_pro.core import projectdata
    if path:
        result = projectdata.explain(_normalize_bundle_path(path), alternative, with_notes)
        doc = find_document(path) if bridge.is_logic_running() else None
        if doc and doc["modified"]:
            result["warning"] = ("this project is open in Logic with unsaved changes; they are not "
                                 "included (run `project explain` without a path to include them)")
        return result
    return _snapshot_explain(_require_document(session), timeout, with_notes)


def diff_projects(session: Session, a: str, b: str | None = None,
                  timeout: float = 120.0) -> dict:
    """What changed from saved project ``a`` to ``b`` (default: the open document now)."""
    from cli_anything.logic_pro.core import projectdata
    before = explain_project(session, a, timeout=timeout)
    after = explain_project(session, b, timeout=timeout)
    result = projectdata.diff(before, after)
    result["b_state"] = after.get("source_state", "saved")
    return result
