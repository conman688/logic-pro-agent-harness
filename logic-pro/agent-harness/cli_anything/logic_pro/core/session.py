"""Persistent harness session with a 50-level deep-copy undo/redo stack.

The session is the harness's own view of what it has done to Logic Pro (open
project, tracks it added, transport it last commanded). It persists to
``~/.cli-anything-logic-pro/session.json`` (override the directory with
``CLI_ANYTHING_LOGIC_PRO_HOME``) so one-shot CLI invocations share state.

Undo/redo here rewinds *harness state only*; it does not send Cmd-Z to Logic.
"""

from __future__ import annotations

import contextlib
import copy
import json
import os
import tempfile
import time
from pathlib import Path

MAX_UNDO = 50
SESSION_VERSION = 1

DEFAULT_STATE: dict = {
    "project_path": None,
    "project_name": None,
    "selected_track": None,
    "tempo_bpm": 120.0,
    "time_signature": "4/4",
    "transport": "stopped",
    "position": "1 1 1 1",
    "dirty": False,
    "tracks": [],
    "loops": [],  # loops placed by `sounds place` (track, bar, file, key...) for `audio verify`
}
TRANSPORT_STATES = ("stopped", "playing", "recording")


def harness_home() -> Path:
    return Path(os.environ.get("CLI_ANYTHING_LOGIC_PRO_HOME",
                               Path.home() / ".cli-anything-logic-pro")).expanduser()


def default_session_path() -> Path:
    return harness_home() / "session.json"


@contextlib.contextmanager
def _file_lock(path):
    """An exclusive flock on ``<path>.lock`` for one read-modify-write (X1 C19)."""
    lock = f"{os.path.abspath(path)}.lock"
    os.makedirs(os.path.dirname(lock), exist_ok=True)
    with open(lock, "a") as f:
        try:
            import fcntl
            fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        except (ImportError, OSError):
            pass
        try:
            yield
        finally:
            try:
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)
            except (NameError, OSError):
                pass


def _atomic_save_json(path, data, **dump_kwargs) -> None:
    """Write via a private temp file and rename, so a reader sees the old or the new file,
    never a truncated one (X1 C19)."""
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".session-", suffix=".json", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, **dump_kwargs)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


class Session:
    def __init__(self, path: str | os.PathLike | None = None):
        self.path = Path(path) if path else default_session_path()
        self.state: dict = copy.deepcopy(DEFAULT_STATE)
        self.undo_stack: list[dict] = []
        self.redo_stack: list[dict] = []
        self.warning: str | None = None
        self._load()

    # ── persistence ──────────────────────────────────────────────────
    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8") or "{}")
            state = data.get("state", {})
            if not isinstance(state, dict):
                raise ValueError("state is not an object")
        except (ValueError, OSError) as exc:
            backup = self.path.with_name(f"{self.path.name}.corrupt-{int(time.time())}")
            self.path.rename(backup)
            self.warning = f"Session file was unreadable ({exc}); moved to {backup}"
            return
        self.state = {**copy.deepcopy(DEFAULT_STATE), **state}
        self.undo_stack = list(data.get("undo", []))[-MAX_UNDO:]
        self.redo_stack = list(data.get("redo", []))[-MAX_UNDO:]

    def save(self) -> None:
        with _file_lock(self.path):
            self._write()

    def _write(self) -> None:
        _atomic_save_json(self.path, {
            "version": SESSION_VERSION,
            "state": self.state,
            "undo": self.undo_stack,
            "redo": self.redo_stack,
        }, indent=2)

    @contextlib.contextmanager
    def _transaction(self):
        """Lock, re-read what other sessions wrote, change, write (X1 C19): an update never
        writes this object's stale snapshot over another session's changes."""
        with _file_lock(self.path):
            self._load()
            yield
            self._write()

    # ── undo / redo ──────────────────────────────────────────────────
    def snapshot(self, label: str = "change") -> None:
        """Push a deep copy of the current state; clears redo (new branch)."""
        self.undo_stack.append({"label": label, "state": copy.deepcopy(self.state)})
        if len(self.undo_stack) > MAX_UNDO:
            del self.undo_stack[: len(self.undo_stack) - MAX_UNDO]
        self.redo_stack.clear()

    def undo(self) -> str:
        with self._transaction():
            if not self.undo_stack:
                raise IndexError("Nothing to undo")
            entry = self.undo_stack.pop()
            self.redo_stack.append({"label": entry["label"], "state": copy.deepcopy(self.state)})
            self.state = entry["state"]
        return entry["label"]

    def redo(self) -> str:
        with self._transaction():
            if not self.redo_stack:
                raise IndexError("Nothing to redo")
            entry = self.redo_stack.pop()
            self.undo_stack.append({"label": entry["label"], "state": copy.deepcopy(self.state)})
            self.state = entry["state"]
        return entry["label"]

    # ── mutation ─────────────────────────────────────────────────────
    def update(self, label: str, **changes) -> dict:
        """Snapshot, apply ``changes``, persist. Unknown keys are rejected."""
        unknown = set(changes) - set(DEFAULT_STATE)
        if unknown:
            raise KeyError(f"Unknown session fields: {sorted(unknown)}")
        if "transport" in changes and changes["transport"] not in TRANSPORT_STATES:
            raise ValueError(f"transport must be one of {TRANSPORT_STATES}")
        with self._transaction():
            self.snapshot(label)
            self.state.update(copy.deepcopy(changes))
        return self.state

    def reset(self) -> None:
        with self._transaction():
            self.snapshot("reset")
            self.state = copy.deepcopy(DEFAULT_STATE)

    def history(self) -> dict:
        return {
            "undo": [e["label"] for e in self.undo_stack],
            "redo": [e["label"] for e in self.redo_stack],
            "max_depth": MAX_UNDO,
        }

    def to_dict(self) -> dict:
        return {
            **copy.deepcopy(self.state),
            "session_file": str(self.path),
            "undo_depth": len(self.undo_stack),
            "redo_depth": len(self.redo_stack),
        }
